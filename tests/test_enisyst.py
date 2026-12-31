"""Tests against a local fake of eniserv.de.

Author: Sascha Speidel
Created: 2026-12-28
"""

import asyncio
from datetime import UTC, datetime, timedelta
import logging
from unittest.mock import patch

import aiohttp
from aiohttp import web
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.core import State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache_with_extra_data,
)

from custom_components.enisyst import api, async_remove_config_entry_device
from custom_components.enisyst.const import DOMAIN
from custom_components.enisyst.coordinator import FAILURE_TOLERANCE
from custom_components.enisyst.diagnostics import async_get_config_entry_diagnostics
from custom_components.enisyst.session import SessionTracker

DATA = {"username": "user@example.com", "password": "old", "station_id": "001122AABBCC"}
UNIQUE_ID = "user@example.com_001122AABBCC"
NOON = datetime(2026, 12, 31, 12, tzinfo=UTC)
LOGIN_FORM = '<form><input name="log"><input name="pwd"></form>'


class FakeServer:
    """Imitates the login redirect behaviour of eniserv.de."""

    def __init__(self) -> None:
        self.password = "old"
        self.session = 0  # increase to expire all issued cookies
        self.logins = 0
        self.status = 200
        self.delay = 0.0
        self.unauthenticated_status = 307
        self.chargers = [
            {
                "serialnumber": "S1",
                "Bezeichnung": "Box",
                "power": 7000,
                "ocppConnected": True,
                "enabled": False,
                "firmware": "6.6",
                "userId": "secret-card",
            }
        ]

    async def login(self, request: web.Request) -> web.Response:
        if self.status != 200:
            return web.Response(status=self.status)
        if request.method == "POST":
            self.logins += 1
            if (await request.post())["pwd"] == self.password:
                resp = web.Response(status=302, headers={"Location": "/wp-admin/"})
                resp.set_cookie("wordpress_logged_in_x", str(self.session))
                return resp
        return web.Response(text=LOGIN_FORM, content_type="text/html")

    async def list_chargers(self, request: web.Request) -> web.Response:
        await asyncio.sleep(self.delay)
        if self.status != 200:
            return web.Response(status=self.status)
        if request.cookies.get("wordpress_logged_in_x") != str(self.session):
            return web.Response(
                status=self.unauthenticated_status, headers={"Location": "/login/"}
            )
        return web.json_response(self.chargers)


@pytest.fixture
async def server(hass, socket_enabled):
    """Run the fake server and point the client to it."""
    fake = FakeServer()
    app = web.Application()
    app.router.add_route("*", "/login/", fake.login)
    app.router.add_get("/enilyser/{station}/apiv4/objects/ls", fake.list_chargers)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    sessions = []

    def create_session(_hass):
        # unsafe=True: aiohttp ignores cookies from IP addresses by default
        session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
        sessions.append(session)
        return session

    with (
        patch.object(api, "BASE_URL", base),
        patch.object(api, "LOGIN_URL", f"{base}/login/"),
        patch.object(api, "API_BASE", f"{base}/enilyser"),
        patch.object(api, "REQUEST_TIMEOUT", aiohttp.ClientTimeout(total=0.5)),
        patch("custom_components.enisyst.async_create_clientsession", create_session),
        patch(
            "custom_components.enisyst.config_flow.async_create_clientsession",
            create_session,
        ),
    ):
        yield fake
        for session in sessions:
            await session.close()
        await runner.cleanup()


async def setup_entry(hass) -> MockConfigEntry:
    """Add and set up a config entry."""
    entry = MockConfigEntry(
        domain=DOMAIN, data=DATA, unique_id=UNIQUE_ID, minor_version=2
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def reauth_flows(hass) -> list:
    """Return all open reauthentication dialogs."""
    return [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"]["source"] == SOURCE_REAUTH
    ]


async def test_setup_creates_sensors(hass, server):
    entry = await setup_entry(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.box_power").state == "7000"
    assert server.logins == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("problem", ["error", "timeout"])
async def test_setup_retries_if_server_has_a_problem(hass, server, problem):
    if problem == "error":
        server.status = 503
    else:
        server.delay = 2
    entry = await setup_entry(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not reauth_flows(hass)


@pytest.mark.parametrize("status", [307, 401])
async def test_expired_session_logs_in_again(hass, server, status):
    server.unauthenticated_status = status
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    server.session += 1
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.failure_count == 0
    assert server.logins == 2


@pytest.mark.parametrize("problem", ["api_error", "timeout", "login_error"])
async def test_outage_is_tolerated_then_unavailable(hass, server, problem):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    if problem == "timeout":
        server.delay = 2
    else:
        server.status = 503
    if problem == "login_error":
        coordinator.client._last_login = None
    for _ in range(FAILURE_TOLERANCE - 1):
        await coordinator.async_refresh()
        assert hass.states.get("sensor.box_power").state == "7000"
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.box_power").state == "unavailable"
    assert not reauth_flows(hass)

    server.status, server.delay = 200, 0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.box_power").state == "7000"


async def test_changed_password_starts_reauth_and_recovers(hass, server):
    entry = await setup_entry(hass)
    server.password = "new"
    server.session += 1
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    (flow,) = reauth_flows(hass)

    # A wrong password keeps the dialog open
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"password": "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"password": "new"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data == {**DATA, "password": "new"}
    assert entry.state is ConfigEntryState.LOADED


async def test_rejected_login_ignores_old_cookie(hass, server):
    entry = await setup_entry(hass)
    client = entry.runtime_data.client
    server.password = "new"
    with pytest.raises(api.EnisystAuthError):
        await client.async_login()


async def start_flow(hass, source, entry=None):
    """Open a config flow and return the first form."""
    context = {"source": source}
    if entry:
        context["entry_id"] = entry.entry_id
    return await hass.config_entries.flow.async_init(DOMAIN, context=context)


@pytest.mark.parametrize(
    ("problem", "error"),
    [
        ("password", "invalid_auth"),
        ("server", "cannot_connect"),
        ("empty", "no_chargepoints"),
        ("bug", "unknown"),
    ],
)
async def test_user_flow_recovers_from_errors(hass, server, problem, error):
    chargers = server.chargers
    if problem == "password":
        server.password = "other"
    elif problem == "server":
        server.status = 503
    elif problem == "empty":
        server.chargers = []
    flow = await start_flow(hass, SOURCE_USER)
    with patch.object(
        api.EnisystApiClient,
        "async_get_chargepoints",
        autospec=True,
        side_effect=RuntimeError
        if problem == "bug"
        else api.EnisystApiClient.async_get_chargepoints,
    ):
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    assert result["errors"] == {"base": error}

    server.password, server.status, server.chargers = "old", 200, chargers
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    assert result["result"].unique_id == UNIQUE_ID


async def test_user_flow_rejects_duplicate(hass, server):
    await setup_entry(hass)
    flow = await start_flow(hass, SOURCE_USER)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_changes_account(hass, server):
    entry = await setup_entry(hass)
    flow = await start_flow(hass, SOURCE_RECONFIGURE, entry)
    server.password = "new"
    account = {"username": "new@example.com", "password": "wrong"}
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], account)
    assert result["errors"] == {"base": "invalid_auth"}

    account["password"] = "new"
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], account)
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**DATA, **account}
    assert entry.unique_id == "new@example.com_001122AABBCC"
    assert entry.state is ConfigEntryState.LOADED


async def test_reconfigure_keeps_account_and_changes_password(hass, server):
    entry = await setup_entry(hass)
    server.password = "new"
    flow = await start_flow(hass, SOURCE_RECONFIGURE, entry)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": DATA["username"], "password": "new"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == UNIQUE_ID


async def test_reconfigure_rejects_account_of_other_entry(hass, server):
    entry = await setup_entry(hass)
    MockConfigEntry(
        domain=DOMAIN, unique_id="other@example.com_001122AABBCC", minor_version=2
    ).add_to_hass(hass)
    flow = await start_flow(hass, SOURCE_RECONFIGURE, entry)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "other@example.com", "password": "old"}
    )
    assert result["reason"] == "already_configured"


async def test_binary_sensors(hass, server):
    await setup_entry(hass)
    assert hass.states.get("binary_sensor.box_ocpp_connected").state == "on"
    assert hass.states.get("binary_sensor.box_enabled").state == "off"
    # The fake server does not report this value
    assert hass.states.get("binary_sensor.box_modbus_connected").state == "unknown"


async def test_migration_removes_replaced_sensors_only(hass, server):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=UNIQUE_ID)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key in ("ocpp_connected", "enabled", "power"):
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"001122AABBCC_S1_{key}",
            config_entry=entry,
            suggested_object_id=f"my_{key}",
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 2
    assert registry.async_get("sensor.my_ocpp_connected") is None
    assert registry.async_get("sensor.my_enabled") is None
    # Other entities keep the ID that the user knows
    assert hass.states.get("sensor.my_power").state == "7000"


async def test_new_and_removed_chargers(hass, server):
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    box_1 = server.chargers[0]
    server.chargers = [box_1, {"serialnumber": "S2", "power": 1}]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    # A charger without a name uses its serial number
    assert hass.states.get("sensor.s2_power").state == "1"

    server.chargers = [box_1]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.s2_power").state == "unavailable"
    assert hass.states.get("sensor.box_power").state == "7000"

    # Only the charger that is gone may be deleted
    registry = dr.async_get(hass)
    device_1 = registry.async_get_device_by_identifier((DOMAIN, "S1"), entry.entry_id)
    device_2 = registry.async_get_device_by_identifier((DOMAIN, "S2"), entry.entry_id)
    assert device_1.serial_number == "S1"
    assert device_1.model is None
    assert not await async_remove_config_entry_device(hass, entry, device_1)
    assert await async_remove_config_entry_device(hass, entry, device_2)


async def test_outage_is_logged_once(hass, server, caplog):
    entry = await setup_entry(hass)
    caplog.clear()
    server.status = 503
    for _ in range(FAILURE_TOLERANCE + 3):
        await entry.runtime_data.async_refresh()
    server.status = 200
    await entry.runtime_data.async_refresh()
    messages = [
        r.getMessage()
        for r in caplog.records
        if "enisyst" in r.name and r.levelno >= logging.INFO
    ]
    assert len(messages) == 2, messages
    assert "not reachable" in messages[0]
    assert "recovered" in messages[1]


async def test_diagnostics_contain_no_personal_data(hass, server):
    entry = await setup_entry(hass)
    result = await async_get_config_entry_diagnostics(hass, entry)
    (charger,) = result["chargers"]
    assert charger["values"]["power"] == 7000
    assert "userId" in charger["other_fields"]
    for secret in (*DATA.values(), "secret-card", "S1", "Box"):
        assert f"'{secret}'" not in str(result)


@pytest.mark.parametrize("answer", [{"error": "x"}, "not json"])
async def test_unexpected_answer_is_an_api_error(hass, server, answer):
    entry = await setup_entry(hass)
    if answer == "not json":
        response = web.Response(text="<html></html>")
        with (
            patch.object(web, "json_response", return_value=response),
            pytest.raises(api.EnisystApiError),
        ):
            await entry.runtime_data.client.async_get_chargepoints()
    else:
        server.chargers = answer
        with pytest.raises(api.EnisystApiError):
            await entry.runtime_data.client.async_get_chargepoints()


async def test_unreachable_login_page_is_an_api_error(hass, server):
    entry = await setup_entry(hass)
    with (
        patch.object(api, "LOGIN_URL", "http://127.0.0.1:1/login/"),
        pytest.raises(api.EnisystApiError),
    ):
        await entry.runtime_data.client.async_login()


async def test_finished_session_is_reported_once(hass, server, freezer):
    box = server.chargers[0]
    box |= {"status": "A", "chargedEnergy": 0, "chargingTime": 0, "userId": ""}
    entry = await setup_entry(hass)
    coordinator = entry.runtime_data
    event_id = "event.box_charging_finished"
    last_id = "sensor.box_last_session"
    assert hass.states.get(event_id).state == "unknown"
    assert hass.states.get(last_id).state == "unknown"

    async def poll(seconds, **values):
        freezer.tick(seconds)
        box.update(values)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        return hass.states.get(event_id)

    await poll(30, status="C", chargingTime=30, userId="card")
    state = await poll(600, chargedEnergy=8, chargingTime=630)
    assert state.state == "unknown"

    # Unplugged while charging: eniserv.de has already reset all values
    state = await poll(30, status="A", chargedEnergy=0, chargingTime=0, userId="")
    assert state.state != "unknown"
    assert state.attributes["event_type"] == "finished"
    assert state.attributes["energy"] == 8
    assert state.attributes["duration"] == 630
    assert state.attributes["user_id"] == "card"
    assert hass.states.get(last_id).state == "8"

    # Neither another poll nor a short outage fires the event again
    assert (await poll(30)).state == state.state
    server.status = 503
    assert (await poll(30)).state == state.state


async def test_last_session_survives_restart(hass, server):
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State("sensor.box_last_session", "12"),
                {"native_value": 12, "native_unit_of_measurement": "kWh"},
            )
        ],
    )
    await setup_entry(hass)
    assert hass.states.get("sensor.box_last_session").state == "12"


def track(*polls):
    """Send polls of (minute, status, energy, plugged-in seconds) to a tracker."""
    tracker = SessionTracker()
    return [
        tracker.update(
            {"status": status, "chargedEnergy": energy, "chargingTime": seconds},
            NOON + timedelta(minutes=minute),
        )
        for minute, status, energy, seconds in polls
    ]


def test_pause_counts_as_one_session():
    results = track(
        (0, "A", 0, 0),
        (1, "C", 0, 30),
        (11, "B", 2, 630),
        (21, "C", 2, 1230),
        (26, "B", 3, 1530),
        (60, "A", 0, 0),
    )
    assert [r and r.energy for r in results] == [None, None, 2, None, 3, None]
    assert results[4].started_at == NOON + timedelta(minutes=1)
    assert results[4].duration == timedelta(minutes=15)


def test_other_car_starts_a_new_session():
    results = track(
        (0, "A", 0, 0),
        (1, "C", 9, 60),
        (11, "B", 9, 660),
        # Swapped so fast that no poll showed a free charger
        (12, "C", 0, 10),
        (15, "B", 1, 190),
    )
    assert results[4].energy == 1
    assert results[4].duration == timedelta(minutes=3)


def test_start_while_charging_and_incomplete_answers():
    results = track((0, "C", 5, 1800), (1, None, None, None), (2, "B", "?", None))
    assert results[:2] == [None, None]
    assert results[2].energy == 5
    assert results[2].started_at == NOON - timedelta(minutes=30)
    assert results[2].duration == timedelta(minutes=32)


def test_no_event_if_car_only_stays_plugged_in():
    assert track((0, "B", 5, 60), (1, "A", 0, 0)) == [None, None]


async def test_diagnostics_show_only_the_structure_of_meter(hass, server):
    server.chargers[0]["meter"] = {"energy": 12.5, "ids": ["abc"], "S12345": 1}
    entry = await setup_entry(hass)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["chargers"][0]["meter_structure"] == {
        "energy": "float",
        "ids": ["str"],
        "**REDACTED**": "int",
    }

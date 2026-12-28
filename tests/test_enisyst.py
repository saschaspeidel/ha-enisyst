"""Tests against a local fake of eniserv.de.

Author: Sascha Speidel
Created: 2026-12-28
"""
import asyncio
from unittest.mock import patch

import aiohttp
import pytest
from aiohttp import web
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.enisyst import api
from custom_components.enisyst.const import DOMAIN
from custom_components.enisyst.coordinator import FAILURE_TOLERANCE

DATA = {"username": "user@example.com", "password": "old", "station_id": "001122AABBCC"}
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

    async def chargers(self, request: web.Request) -> web.Response:
        await asyncio.sleep(self.delay)
        if self.status != 200:
            return web.Response(status=self.status)
        if request.cookies.get("wordpress_logged_in_x") != str(self.session):
            return web.Response(
                status=self.unauthenticated_status, headers={"Location": "/login/"}
            )
        return web.json_response(
            [{"serialnumber": "S1", "Bezeichnung": "Box", "power": 7000}]
        )


@pytest.fixture
async def server(hass, socket_enabled):
    """Run the fake server and point the client to it."""
    fake = FakeServer()
    app = web.Application()
    app.router.add_route("*", "/login/", fake.login)
    app.router.add_get("/enilyser/{station}/apiv4/objects/ls", fake.chargers)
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
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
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
    coordinator = hass.data[DOMAIN][entry.entry_id]
    server.session += 1
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator._failure_count == 0
    assert server.logins == 2


@pytest.mark.parametrize("problem", ["api_error", "timeout", "login_error"])
async def test_outage_is_tolerated_then_unavailable(hass, server, problem):
    entry = await setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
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
    await hass.data[DOMAIN][entry.entry_id].async_refresh()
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
    client = hass.data[DOMAIN][entry.entry_id].client
    server.password = "new"
    with pytest.raises(api.EnisystAuthError):
        await client.async_login()


async def test_user_flow(hass, server):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, "password": "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA

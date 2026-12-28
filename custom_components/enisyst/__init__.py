"""The enisyst Wallbox integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EnisystApiClient
from .const import CONF_STATION_ID, DOMAIN
from .coordinator import EnisystCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up enisyst from a config entry."""
    # A dedicated session is required because the login lives in its cookie jar
    session = async_create_clientsession(hass)
    client = EnisystApiClient(
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        station_id=entry.data[CONF_STATION_ID],
        session=session,
    )

    # The first refresh also performs the login. If eniserv.de is unreachable,
    # it raises ConfigEntryNotReady, so Home Assistant retries automatically.
    # If the credentials are rejected, it starts the reauthentication dialog.
    coordinator = EnisystCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok

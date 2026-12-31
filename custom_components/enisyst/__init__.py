"""The enisyst Wallbox integration."""

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import EnisystApiClient
from .const import CONF_STATION_ID, DOMAIN
from .coordinator import EnisystConfigEntry, EnisystCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.SENSOR]

# Values that were text sensors ("True"/"False") up to version 1.0.x
MOVED_TO_BINARY_SENSOR = (
    "enabled",
    "modbus_connected",
    "ocpp_connected",
    "plug_and_charge",
)


async def async_setup_entry(hass: HomeAssistant, entry: EnisystConfigEntry) -> bool:
    """Set up enisyst from a config entry."""
    # A dedicated session is required because the login lives in its cookie jar
    client = EnisystApiClient(
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        station_id=entry.data[CONF_STATION_ID],
        session=async_create_clientsession(hass),
    )

    # The first refresh also performs the login. If eniserv.de is unreachable,
    # it raises ConfigEntryNotReady, so Home Assistant retries automatically.
    # If the credentials are rejected, it starts the reauthentication dialog.
    coordinator = EnisystCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EnisystConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: EnisystConfigEntry) -> bool:
    """Migrate an entry that was created by an older version."""
    if entry.version == 1 and entry.minor_version < 2:
        # Remove the text sensors that binary sensors have replaced. Otherwise
        # they would stay behind as unavailable entities.
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if entity.domain == Platform.SENSOR and entity.unique_id.endswith(
                tuple(f"_{key}" for key in MOVED_TO_BINARY_SENSOR)
            ):
                registry.async_remove(entity.entity_id)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: EnisystConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow deleting a charger only if eniserv.de no longer reports it."""
    return not any(
        domain == DOMAIN and serial in entry.runtime_data.data
        for domain, serial in device.identifiers
    )

"""Diagnostics support for enisyst Wallbox."""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import EnisystConfigEntry

# Only values that are known to be harmless are included. The API is not
# documented, so other fields may hold personal data such as user or card IDs.
SAFE_KEYS = {
    "chargedEnergy",
    "chargingTime",
    "cm_current",
    "current",
    "enabled",
    "firmware",
    "maxCurrent",
    "minCurrent",
    "modbusConnected",
    "mode",
    "ocppConnected",
    "plugAndCharge",
    "power",
    "regulationReason",
    "status",
    "statusText",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EnisystConfigEntry
) -> dict[str, Any]:
    """Return diagnostics without account data, station ID or serial numbers."""
    coordinator = entry.runtime_data
    return {
        "last_update_success": coordinator.last_update_success,
        "failure_count": coordinator.failure_count,
        "chargers": [
            {
                "values": {k: v for k, v in charger.items() if k in SAFE_KEYS},
                "other_fields": sorted(charger.keys() - SAFE_KEYS),
            }
            for charger in coordinator.data.values()
        ],
    }

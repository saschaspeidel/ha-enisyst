"""Diagnostics support for enisyst Wallbox."""

import re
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

# Keys with longer digit sequences could be serial or card numbers
ID_LIKE_KEY = re.compile(r"\d{4}")


def _describe_structure(value: Any) -> Any:
    """Return the structure of a value: names and types, but no content."""
    if isinstance(value, dict):
        return {
            "**REDACTED**" if ID_LIKE_KEY.search(str(k)) else str(k): (
                _describe_structure(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_describe_structure(item) for item in value]
    return type(value).__name__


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
                # Possibly a meter reading with more precision than chargedEnergy
                "meter_structure": _describe_structure(charger.get("meter")),
            }
            for charger in coordinator.data.values()
        ],
    }

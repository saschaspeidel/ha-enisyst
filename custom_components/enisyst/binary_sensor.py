"""Binary sensor platform for enisyst Wallbox."""

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EnisystConfigEntry
from .entity import EnisystEntity, async_add_chargers

# The coordinator fetches the data for all entities at once
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EnisystBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes an enisyst binary sensor."""

    api_key: str


BINARY_SENSOR_DESCRIPTIONS: tuple[EnisystBinarySensorEntityDescription, ...] = (
    EnisystBinarySensorEntityDescription(
        key="enabled",
        translation_key="enabled",
        api_key="enabled",
    ),
    EnisystBinarySensorEntityDescription(
        key="ocpp_connected",
        translation_key="ocpp_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        api_key="ocppConnected",
    ),
    EnisystBinarySensorEntityDescription(
        key="modbus_connected",
        translation_key="modbus_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        api_key="modbusConnected",
    ),
    EnisystBinarySensorEntityDescription(
        key="plug_and_charge",
        translation_key="plug_and_charge",
        entity_category=EntityCategory.DIAGNOSTIC,
        api_key="plugAndCharge",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnisystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up enisyst binary sensors from a config entry."""
    async_add_chargers(
        entry,
        async_add_entities,
        lambda serial: [
            EnisystBinarySensorEntity(entry.runtime_data, description, serial)
            for description in BINARY_SENSOR_DESCRIPTIONS
        ],
    )


class EnisystBinarySensorEntity(EnisystEntity, BinarySensorEntity):
    """Represents a yes/no value of one enisyst charger."""

    entity_description: EnisystBinarySensorEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return the current value, or None if it is missing."""
        value = self.charger.get(self.entity_description.api_key)
        return value if isinstance(value, bool) else None

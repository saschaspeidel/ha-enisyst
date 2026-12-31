"""Shared code for all enisyst entities."""

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BASE_URL, CONF_STATION_ID, DOMAIN
from .coordinator import EnisystConfigEntry, EnisystCoordinator


class EnisystEntity(CoordinatorEntity[EnisystCoordinator]):
    """Base class for one value of one charger."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: EnisystCoordinator,
        description: EntityDescription,
        serial: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._serial = serial
        station_id = coordinator.config_entry.data[CONF_STATION_ID]
        charger = coordinator.data[serial]
        self._attr_unique_id = f"{station_id}_{serial}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=charger.get("Bezeichnung", serial),
            manufacturer="enisyst / Alfen",
            # Older versions stored the serial number as the model
            model=None,
            serial_number=serial,
            sw_version=charger.get("firmware"),
            configuration_url=f"{BASE_URL}/enilyser/{station_id}/",
        )

    @property
    def available(self) -> bool:
        """Return False if eniserv.de no longer reports the charger."""
        return super().available and self._serial in self.coordinator.data

    @property
    def charger(self) -> dict[str, Any]:
        """Return the latest data of the charger."""
        return self.coordinator.data.get(self._serial, {})


@callback
def async_add_chargers(
    entry: EnisystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    create_entities: Callable[[str], Iterable[Entity]],
) -> None:
    """Create entities for all chargers, also for those that appear later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new_chargers() -> None:
        """Create entities for chargers that are not known yet."""
        for serial in sorted(coordinator.data.keys() - known):
            known.add(serial)
            async_add_entities(create_entities(serial))

    add_new_chargers()
    entry.async_on_unload(coordinator.async_add_listener(add_new_chargers))

"""Sensor platform for enisyst Wallbox."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import EnisystConfigEntry
from .entity import EnisystEntity, async_add_chargers

# The coordinator fetches the data for all entities at once
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EnisystSensorEntityDescription(SensorEntityDescription):
    """Describes an enisyst sensor."""

    value_fn: Callable[[dict[str, Any]], StateType]


SENSOR_DESCRIPTIONS: tuple[EnisystSensorEntityDescription, ...] = (
    EnisystSensorEntityDescription(
        key="status",
        translation_key="status",
        value_fn=lambda d: d.get("status"),
    ),
    EnisystSensorEntityDescription(
        key="status_text",
        translation_key="status_text",
        value_fn=lambda d: d.get("statusText"),
    ),
    EnisystSensorEntityDescription(
        key="power",
        translation_key="power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("power"),
    ),
    EnisystSensorEntityDescription(
        key="current",
        translation_key="current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("current"),
    ),
    EnisystSensorEntityDescription(
        key="cm_current",
        translation_key="cm_current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("cm_current"),
    ),
    EnisystSensorEntityDescription(
        key="max_current",
        translation_key="max_current",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("maxCurrent"),
    ),
    EnisystSensorEntityDescription(
        key="min_current",
        translation_key="min_current",
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("minCurrent"),
    ),
    EnisystSensorEntityDescription(
        key="charged_energy",
        translation_key="charged_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda d: d.get("chargedEnergy"),
    ),
    EnisystSensorEntityDescription(
        key="charging_time",
        translation_key="charging_time",
        # API delivers seconds - HA will display as hours via suggested_unit
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=2,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("chargingTime"),
    ),
    EnisystSensorEntityDescription(
        key="mode",
        translation_key="mode",
        value_fn=lambda d: d.get("mode"),
    ),
    EnisystSensorEntityDescription(
        key="firmware",
        translation_key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("firmware"),
    ),
    EnisystSensorEntityDescription(
        key="regulation_reason",
        translation_key="regulation_reason",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.get("regulationReason"),
    ),
    EnisystSensorEntityDescription(
        key="user_id",
        translation_key="user_id",
        value_fn=lambda d: d.get("userId") or None,
    ),
)

LAST_SESSION_ENERGY = SensorEntityDescription(
    key="last_session_energy",
    translation_key="last_session_energy",
    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    # No state class: this is the result of one session, not a meter
    device_class=SensorDeviceClass.ENERGY,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnisystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up enisyst sensors from a config entry."""
    async_add_chargers(
        entry,
        async_add_entities,
        lambda serial: (
            [
                EnisystSensorEntity(entry.runtime_data, description, serial)
                for description in SENSOR_DESCRIPTIONS
            ]
            + [
                EnisystLastSessionSensor(
                    entry.runtime_data, LAST_SESSION_ENERGY, serial
                )
            ]
        ),
    )


class EnisystSensorEntity(EnisystEntity, SensorEntity):
    """Represents a single sensor for one enisyst charger."""

    entity_description: EnisystSensorEntityDescription

    @property
    def native_value(self) -> StateType:
        """Return the current value from coordinator data."""
        return self.entity_description.value_fn(self.charger)


class EnisystLastSessionSensor(EnisystEntity, RestoreSensor):
    """Energy of the last finished session, kept after unplugging the car."""

    async def async_added_to_hass(self) -> None:
        """Restore the value from before the restart."""
        await super().async_added_to_hass()
        if last_data := await self.async_get_last_sensor_data():
            self._attr_native_value = last_data.native_value

    @callback
    def _handle_coordinator_update(self) -> None:
        """Take over the energy if a session has just ended."""
        session = self.coordinator.finished_sessions.get(self._serial)
        if session and session.energy is not None:
            self._attr_native_value = session.energy
        super()._handle_coordinator_update()

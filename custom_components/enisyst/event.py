"""Event platform for enisyst Wallbox.

Author: Sascha Speidel
Created: 2026-12-31
"""

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EnisystConfigEntry
from .entity import EnisystEntity, async_add_chargers

# The coordinator fetches the data for all entities at once
PARALLEL_UPDATES = 0

EVENT_FINISHED = "finished"

CHARGING_FINISHED = EventEntityDescription(
    key="charging_finished",
    translation_key="charging_finished",
    event_types=[EVENT_FINISHED],
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnisystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up enisyst events from a config entry."""
    async_add_chargers(
        entry,
        async_add_entities,
        lambda serial: [
            EnisystChargingFinishedEvent(entry.runtime_data, CHARGING_FINISHED, serial)
        ],
    )


class EnisystChargingFinishedEvent(EnisystEntity, EventEntity):
    """Fires when a charger stops charging."""

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire the event if the latest poll shows the end of a session."""
        if session := self.coordinator.finished_sessions.get(self._serial):
            self._trigger_event(
                EVENT_FINISHED,
                {
                    "energy": session.energy,
                    "duration": round(session.duration.total_seconds()),
                    "started_at": session.started_at.isoformat(),
                    "ended_at": session.ended_at.isoformat(),
                    "user_id": session.user_id,
                },
            )
        super()._handle_coordinator_update()

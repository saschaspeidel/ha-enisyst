"""DataUpdateCoordinator for enisyst Wallbox."""

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import EnisystApiClient, EnisystApiError, EnisystAuthError
from .const import DOMAIN, SCAN_INTERVAL_SECONDS
from .session import ChargingSession, SessionTracker

_LOGGER = logging.getLogger(__name__)

# Number of consecutive failures before entities go unavailable.
# At 30s poll interval this means ~2.5 minutes of tolerance.
FAILURE_TOLERANCE = 5

type EnisystConfigEntry = ConfigEntry[EnisystCoordinator]


class EnisystCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Poll the eniserv.de API and provide the chargers by serial number.

    Consecutive failures are counted. Only after FAILURE_TOLERANCE
    consecutive failed polls is UpdateFailed raised, which causes HA
    to mark entities as unavailable. During the tolerance window the
    last known good data is kept.

    Rejected credentials are not tolerated: they start the
    reauthentication dialog right away.
    """

    config_entry: EnisystConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: EnisystConfigEntry, client: EnisystApiClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.client = client
        # Counts consecutive failed API calls
        self.failure_count = 0
        # Sessions that ended with the latest poll, by serial number
        self.finished_sessions: dict[str, ChargingSession] = {}
        self._trackers: dict[str, SessionTracker] = {}

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Fetch latest charger data, tolerating short API outages."""
        # Listeners are also called after a failed poll. An event must not fire
        # twice, so the sessions of the previous poll are dropped first.
        self.finished_sessions = {}

        try:
            chargepoints = await self.client.async_get_chargepoints()
        except EnisystAuthError as exc:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from exc
        except EnisystApiError as exc:
            self.failure_count += 1

            # self.data is None until the first successful poll
            if self.data and self.failure_count < FAILURE_TOLERANCE:
                _LOGGER.debug(
                    "Keeping last data after failed poll %d of %d: %s",
                    self.failure_count,
                    FAILURE_TOLERANCE,
                    exc,
                )
                return self.data

            # The base class logs this once, and once more on recovery
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(exc)},
            ) from exc

        self.failure_count = 0
        chargers = {
            cp["serialnumber"]: cp for cp in chargepoints if "serialnumber" in cp
        }
        now = dt_util.utcnow()
        for serial, charger in chargers.items():
            tracker = self._trackers.setdefault(serial, SessionTracker())
            if session := tracker.update(charger, now):
                self.finished_sessions[serial] = session
        return chargers

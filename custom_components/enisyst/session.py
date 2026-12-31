"""Detect finished charging sessions from the polled charger data.

Author: Sascha Speidel
Created: 2026-12-31
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Status codes of eniserv.de: A = free, B = occupied, C = charging
STATUS_FREE = "A"
STATUS_CHARGING = "C"


@dataclass(frozen=True, kw_only=True)
class ChargingSession:
    """A charging session, counted from plugging in the car."""

    energy: float | None
    duration: timedelta
    started_at: datetime
    ended_at: datetime
    user_id: str | None


def _number(value: Any) -> float | None:
    """Return the value if it is a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


class SessionTracker:
    """Follow one charger and report when it stops charging.

    eniserv.de sets energy, time and user back as soon as the car is
    unplugged. If that happens while the car is charging, the poll that shows
    the end no longer contains the values. So the last ones are kept here.

    If charging pauses and continues with the car still plugged in, each stop
    is reported, with the totals since the car was plugged in. This matches
    how eniserv.de counts the energy.
    """

    def __init__(self) -> None:
        """Initialize the tracker."""
        self._seen = False
        # Set while the charger is charging
        self._charging_since: datetime | None = None
        self._plugged_in_seconds: float | None = None
        self._reset()

    def _reset(self) -> None:
        """Forget the values of the previous car."""
        self._started_at: datetime | None = None
        self._duration = timedelta()
        self._energy: float | None = None
        self._user_id: str | None = None

    def update(self, charger: dict[str, Any], now: datetime) -> ChargingSession | None:
        """Process one poll; return the session if charging has just stopped."""
        status = charger.get("status")
        if not isinstance(status, str):
            # Incomplete answer: it does not say whether charging has stopped
            return None

        first_poll = not self._seen
        self._seen = True
        # "chargingTime" counts from plugging in, not from the start of charging
        plugged_in_seconds = _number(charger.get("chargingTime"))

        if self._charging_since is None and (
            status == STATUS_FREE or self._is_other_car(plugged_in_seconds)
        ):
            self._reset()
        self._plugged_in_seconds = plugged_in_seconds

        if status != STATUS_FREE:
            self._remember_values(charger)

        if status == STATUS_CHARGING:
            if self._charging_since is None:
                self._charging_since = now
                if first_poll and plugged_in_seconds is not None:
                    # Home Assistant started while the car was charging. The
                    # time of plugging in is the best guess for the start.
                    self._charging_since -= timedelta(seconds=plugged_in_seconds)
                if self._started_at is None:
                    self._started_at = self._charging_since
            return None

        if self._charging_since is None or self._started_at is None:
            return None

        self._duration += now - self._charging_since
        self._charging_since = None
        session = ChargingSession(
            energy=self._energy,
            duration=self._duration,
            started_at=self._started_at,
            ended_at=now,
            user_id=self._user_id,
        )
        if status == STATUS_FREE:
            self._reset()
        return session

    def _is_other_car(self, plugged_in_seconds: float | None) -> bool:
        """Return True if cars were swapped between two polls."""
        return (
            plugged_in_seconds is not None
            and self._plugged_in_seconds is not None
            and plugged_in_seconds < self._plugged_in_seconds
        )

    def _remember_values(self, charger: dict[str, Any]) -> None:
        """Keep the latest energy and user of the current car."""
        energy = _number(charger.get("chargedEnergy"))
        if energy is not None:
            self._energy = max(energy, self._energy or 0)
        if user_id := charger.get("userId"):
            self._user_id = str(user_id)

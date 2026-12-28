"""enisyst API client with automatic WordPress cookie refresh."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp
from yarl import URL

from .const import (
    API_BASE,
    BASE_URL,
    COOKIE_REFRESH_INTERVAL_SECONDS,
    LOGIN_URL,
    REQUEST_TIMEOUT_SECONDS,
    USER_AGENT,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)


def _is_login_url(url: str) -> bool:
    """Return True if the URL points to the login page."""
    return URL(url).path.rstrip("/") == URL(LOGIN_URL).path.rstrip("/")


class EnisystAuthError(Exception):
    """Raised when eniserv.de rejects the credentials."""


class EnisystApiError(Exception):
    """Raised when an API call fails for any other reason."""


class EnisystSessionExpiredError(EnisystApiError):
    """Raised when the server no longer accepts the session cookie."""


class EnisystApiClient:
    """Async HTTP client for eniserv.de with automatic cookie refresh."""

    def __init__(
        self,
        username: str,
        password: str,
        station_id: str,
        session: aiohttp.ClientSession,
    ) -> None:
        self._username = username
        self._password = password
        self._station_id = station_id
        self._session = session
        # None means "not logged in"
        self._last_login: float | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    async def async_login(self) -> None:
        """Perform WordPress form login and store session cookies.

        Raises EnisystAuthError only if the credentials were rejected. All
        other problems (timeout, server error) raise EnisystApiError.
        """
        # The username is personal data, so it is not written to the log
        _LOGGER.debug("Logging in to eniserv.de")

        # Drop old cookies. Otherwise a leftover session cookie would make a
        # rejected login look successful.
        self._last_login = None
        self._session.cookie_jar.clear()

        try:
            # Step 1: GET login page to receive the test cookie
            async with self._session.get(
                LOGIN_URL,
                headers={"User-Agent": USER_AGENT},
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ):
                pass  # cookie jar is updated automatically by aiohttp

            # Step 2: POST credentials
            async with self._session.post(
                LOGIN_URL,
                data={
                    "Accept": "text/html",
                    "log": self._username,
                    "pwd": self._password,
                    "redirect_to": f"{BASE_URL}/wp-admin/",
                    "rememberme": "forever",
                    "submit": "Log In",
                    "testcookie": "1",
                },
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": USER_AGENT,
                },
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                status = resp.status
                location = resp.headers.get("Location", "")
                body = await resp.text(errors="replace")
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise EnisystApiError(f"Login request failed: {exc!r}") from exc

        if any(
            cookie.key.startswith("wordpress_logged_in")
            for cookie in self._session.cookie_jar
        ):
            self._last_login = time.monotonic()
            _LOGGER.debug("Login successful")
            return

        # WordPress shows the login form again if the credentials are wrong.
        # Anything else (e.g. a maintenance page) is a server problem.
        if (status == 200 and 'name="pwd"' in body) or (
            300 <= status < 400 and _is_login_url(location)
        ):
            raise EnisystAuthError("eniserv.de rejected the credentials")
        raise EnisystApiError(f"Unexpected login response (HTTP {status})")

    async def async_ensure_authenticated(self) -> None:
        """Log in if there is no session yet or the cookie is too old."""
        async with self._lock:
            if (
                self._last_login is None
                or time.monotonic() - self._last_login
                >= COOKIE_REFRESH_INTERVAL_SECONDS
            ):
                await self.async_login()

    # ------------------------------------------------------------------
    # API calls
    # ------------------------------------------------------------------

    async def async_get_chargepoints(self) -> list[dict[str, Any]]:
        """GET /enilyser/{station}/apiv4/objects/ls – list all chargers."""
        await self.async_ensure_authenticated()
        url = f"{API_BASE}/{self._station_id}/apiv4/objects/ls"
        return await self._get_json(url)

    async def async_get_assigned_chargepoints(self) -> list[dict[str, Any]]:
        """GET /enilyser/{station}/getassignedchargepoints."""
        await self.async_ensure_authenticated()
        url = (
            f"{API_BASE}/{self._station_id}/getassignedchargepoints"
            f"?reference={self._username}"
        )
        return await self._get_json(url)

    async def async_get_allowed_charging_modes(self) -> list[Any]:
        """GET /enilyser/{station}/getallowedchargingmodes."""
        await self.async_ensure_authenticated()
        url = (
            f"{API_BASE}/{self._station_id}/getallowedchargingmodes"
            f"?reference={self._username}"
        )
        return await self._get_json(url)

    async def async_check_park_manager(self) -> bool:
        """GET /enilyser/{station}/whitelist/checkIfChargingParkManager."""
        await self.async_ensure_authenticated()
        url = (
            f"{API_BASE}/{self._station_id}/whitelist/checkIfChargingParkManager"
            f"?reference={self._username}"
        )
        async with self._session.get(
            url, headers={"User-Agent": USER_AGENT}
        ) as resp:
            resp.raise_for_status()
            text = await resp.text()
            return text.strip().lower() == "true"

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _get_json(self, url: str) -> Any:
        """Return parsed JSON; on an expired session, log in once and retry."""
        try:
            return await self._request_json(url)
        except EnisystSessionExpiredError:
            _LOGGER.debug("Session expired, logging in again")
            self._last_login = None
            await self.async_ensure_authenticated()
            return await self._request_json(url)

    async def _request_json(self, url: str) -> Any:
        """Perform a single GET request and return parsed JSON."""
        try:
            async with self._session.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT
            ) as resp:
                # eniserv.de does not answer 401 for an expired session. It
                # redirects to the login page, which aiohttp follows.
                if resp.status in (401, 403) or _is_login_url(str(resp.url)):
                    raise EnisystSessionExpiredError(
                        "eniserv.de did not accept the session"
                    )
                resp.raise_for_status()
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise EnisystApiError(f"API request failed: {exc!r}") from exc
        except ValueError as exc:
            raise EnisystApiError("API response is not valid JSON") from exc

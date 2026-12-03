"""Async client for the Emfit QS cloud API.

Auth model (same flow the Emfit web dashboard uses):
  POST /api/v1/login  {"username": <email>, "password": <password>}
    -> {"token": <HS512 JWT>, ...}
  The JWT's exp claim is ~7 days out; we refresh a day early and re-login
  once on a 401. Data endpoints are filled in by the coordinator layer.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path
import time
from typing import Any

import aiohttp

from .const import API_BASE, LOGIN_URL, TOKEN_REFRESH_MARGIN_S

_LOGGER = logging.getLogger(__name__)

# Identify ourselves honestly: an explicit product user agent, so Emfit can
# tell this integration's traffic apart.
def _version() -> str:
    try:
        manifest = Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
        return str(json.loads(manifest).get("version", "0"))
    except (OSError, ValueError):
        return "0"


_USER_AGENT = f"emfit-qs-homeassistant/{_version()} (unofficial community integration)"
_HEADERS = {"User-Agent": _USER_AGENT, "Accept": "application/json"}


class EmfitAuthError(Exception):
    """Login rejected (bad credentials or account issue)."""


class EmfitApiError(Exception):
    """Transport or unexpected-response failure. status = HTTP status, if any;
    retry_after = the server's Retry-After in seconds, if it sent one."""

    def __init__(
        self, message: str, status: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _retry_after(resp: aiohttp.ClientResponse) -> float | None:
    value = resp.headers.get("Retry-After")
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None  # an HTTP-date; the caller's own backoff applies


def _jwt_exp(token: str) -> float | None:
    """Extract the exp claim (unix seconds) from a JWT without verifying it."""
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        exp = payload.get("exp")
        return float(exp) if exp is not None else None
    except (IndexError, ValueError, json.JSONDecodeError):
        return None


class EmfitCloudClient:
    """Minimal Emfit QS cloud client with managed token lifecycle."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._login_lock = asyncio.Lock()

    @property
    def token_expires_at(self) -> float:
        return self._token_exp

    async def async_login(self) -> None:
        """Log in and store a fresh bearer token (single-flight)."""
        async with self._login_lock:
            if self._token_is_fresh():
                return  # another caller refreshed while we waited
            try:
                resp = await self._session.post(
                    LOGIN_URL,
                    json={"username": self._username, "password": self._password},
                    headers=_HEADERS,
                    timeout=aiohttp.ClientTimeout(total=30),
                )
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                raise EmfitApiError(f"login transport failure: {err}") from err

            if resp.status in (400, 401, 403):
                raise EmfitAuthError(f"login rejected: HTTP {resp.status}")
            if resp.status != 200:
                raise EmfitApiError(f"login failed: HTTP {resp.status}")

            data = await resp.json(content_type=None)
            token = data.get("token")
            if not token:
                raise EmfitApiError("login succeeded but no token in response")

            exp = _jwt_exp(token)
            # Fall back to 6 days if the exp claim is unparseable.
            self._token_exp = exp if exp is not None else time.time() + 6 * 86400
            self._token = token
            _LOGGER.debug(
                "Emfit login OK; token expires %s",
                time.strftime("%Y-%m-%d %H:%M", time.localtime(self._token_exp)),
            )

    def _token_is_fresh(self) -> bool:
        return (
            self._token is not None
            and time.time() < self._token_exp - TOKEN_REFRESH_MARGIN_S
        )

    async def _async_ensure_token(self) -> str:
        if not self._token_is_fresh():
            await self.async_login()
        assert self._token is not None
        return self._token

    async def async_get(self, path: str, **params: Any) -> Any:
        """GET an API path (relative to /api/v1), re-logging-in once on 401."""
        for attempt in (1, 2):
            token = await self._async_ensure_token()
            try:
                resp = await self._session.get(
                    f"{API_BASE}/{path.lstrip('/')}",
                    params=params or None,
                    headers={**_HEADERS, "Authorization": f"Bearer {token}"},
                    timeout=aiohttp.ClientTimeout(total=30),
                )
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                raise EmfitApiError(f"GET {path} transport failure: {err}") from err

            if resp.status == 401 and attempt == 1:
                _LOGGER.debug("401 on %s — forcing re-login", path)
                self._token = None
                continue
            if resp.status != 200:
                raise EmfitApiError(
                    f"GET {path} failed: HTTP {resp.status}", resp.status, _retry_after(resp)
                )
            return await resp.json(content_type=None)
        raise EmfitApiError(f"GET {path}: unauthorized after re-login")

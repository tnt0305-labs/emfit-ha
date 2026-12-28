"""Local push: the QS controller POSTs each reading to an HA webhook.

Set the controller's REST API "Server URL" (http://<controller>/sleep_config.html)
to the webhook URL this entry shows. The controller:
  - POSTs a JSON reading every 20-120 s (configurable on that page) and at
    once when in_bed / restless / fast movement / intention to leave changes;
  - sends a GET to the same URL when its "Refresh status" button is used;
  - treats only 200/201 as delivered. Older firmware stalled its whole feed
    (cloud included) on a 202, so this handler always answers a plain 200,
    even for readings it ignores.

No store-and-forward on the controller: readings sent while HA is down or
restarting are gone. No HRV either: Emfit computes that in its cloud.

This module is only the feed. EmfitQsCoordinator owns it and merges it with
the cloud feed when both are configured.
"""

from __future__ import annotations

import hmac
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from aiohttp import web

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

_LOGGER = logging.getLogger(__name__)

WATCHDOG_INTERVAL = timedelta(seconds=10)


class EmfitLocalFeed:
    """Receives pushes, keeps a rolling buffer and the newest raw reading."""

    def __init__(
        self,
        hass: HomeAssistant,
        serial: str,
        token: str | None,
        stale_s: int,
        buffer_window_s: int,
        on_update: Callable[[], None],
        on_push: Callable[[], None],
    ) -> None:
        self.hass = hass
        self.serial = serial
        self.token = token or None
        self.stale_s = stale_s
        self.buffer_window_s = buffer_window_s
        self._on_update = on_update
        self._on_push = on_push  # after each reading accepted from the mat

        # t_ms -> {"hr": int|None, "rr": float|None, "mv": int|None}
        self.points: dict[int, dict[str, Any]] = {}
        # t_ms -> in_bed, every reading (empty bed included): the card's
        # presence strip. The cloud has no equivalent history.
        self.bed: dict[int, bool] = {}
        self.reading: dict[str, Any] = {}  # newest raw reading, as posted
        self.reading_t_ms: int | None = None
        self.presence: dict[str, Any] = {"isPresent": None, "fromMs": None}
        self._last_rx: float | None = None  # monotonic time of newest POST
        self._was_alive = False

    # ------------------------------------------------------------- lifecycle

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start the staleness watchdog; returns the cancel callback."""
        return async_track_time_interval(self.hass, self._watchdog, WATCHDOG_INTERVAL)

    @callback
    def _watchdog(self, _now: datetime | None) -> None:
        if self._was_alive and not self.alive:
            _LOGGER.warning(
                "No local reading from Emfit QS %s for over %d s",
                self.serial,
                self.stale_s,
            )
            self._was_alive = False
            self._on_update()

    @property
    def alive(self) -> bool:
        return (
            self._last_rx is not None
            and time.monotonic() - self._last_rx <= self.stale_s
        )

    # --------------------------------------------------------------- webhook

    async def async_handle_webhook(
        self, hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        if request.method == "GET":
            # The controller's "Refresh status" check.
            return web.json_response({"ok": True})

        if self.token and not self._token_ok(request):
            _LOGGER.warning("Rejected a push with a missing or wrong token")
            return web.Response(status=401)

        try:
            body = await request.json()
        except ValueError:
            _LOGGER.warning("Ignored a push whose body is not JSON")
            return web.json_response({"ok": True})
        if not isinstance(body, dict):
            return web.json_response({"ok": True})

        serial = body.get("serial_number")
        if isinstance(serial, str) and serial.upper() != self.serial.upper():
            _LOGGER.warning(
                "Ignored a push from serial %s (this entry is %s)", serial, self.serial
            )
            return web.json_response({"ok": True})

        self._ingest(body)
        self._last_rx = time.monotonic()
        self._was_alive = True
        self._on_update()
        self._on_push()
        return web.json_response({"ok": True})

    def _token_ok(self, request: web.Request) -> bool:
        """Bearer token, or the same value in the controller's custom header."""
        token = self.token or ""
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], token):
            return True
        return any(
            hmac.compare_digest(v, token)
            for k, v in request.headers.items()
            if k.lower() not in ("authorization", "host", "content-type", "content-length")
        )

    # ---------------------------------------------------------------- ingest

    def _ingest(self, r: dict[str, Any]) -> None:
        t_ms = _reading_time_ms(r)
        self.reading = r
        self.reading_t_ms = t_ms
        self.points[t_ms] = {
            "hr": _as_int(r.get("heart_rate_bpm_estimate")),
            "rr": _as_float(r.get("respiration_rate_bpm_estimate")),
            "mv": _as_int(r.get("activity_level_estimate")),
        }
        in_bed = r.get("in_bed")
        if isinstance(in_bed, bool):
            self.bed[t_ms] = in_bed
        if isinstance(in_bed, bool) and in_bed != self.presence["isPresent"]:
            # fromMs = first reading that showed the new state. Unknown
            # (None) for the state in force when HA started.
            first = self.presence["isPresent"] is None
            self.presence = {"isPresent": in_bed, "fromMs": None if first else t_ms}
        floor_ms = (int(time.time()) - self.buffer_window_s) * 1000
        self.points = {t: v for t, v in self.points.items() if t >= floor_ms}
        self.bed = {t: v for t, v in self.bed.items() if t >= floor_ms}

    def fresh(self, key: str) -> Any:
        return self.reading.get(key) if self.alive else None


def _reading_time_ms(r: dict[str, Any]) -> int:
    """Device timestamp when its clock is synced, else receive time."""
    ts = r.get("timestamp")
    if r.get("time_synchronized") is not False and isinstance(ts, str):
        try:
            return int(
                datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
            )
        except ValueError:
            pass
    return int(time.time() * 1000)


def _as_int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _as_float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None

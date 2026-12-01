"""Polling coordinator: one polite poller per household.

Each refresh makes two GETs:
  /device/status/{device}           -> {description: "present"|..., from: unixMs}
  /monitor/{device}/since/{cursor}  -> measured_datapoints [[ts,hr,rr,mv],...]
                                       hrv_epochs [[ts,rmssd,_,lf%,hf%],...]
                                       (HTTP 400 while nobody is on the mat)

A rolling in-memory buffer (BUFFER_WINDOW_S) is kept for the vitals card and
served over a websocket command; an event on the HA bus tells open cards to
fetch the tail.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EmfitApiError, EmfitAuthError, EmfitCloudClient
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

EVENT_DATA_UPDATED = f"{DOMAIN}_data_updated"

# HRV epochs land late and BACKFILL on the cloud side, so a periodic deep
# pass rewinds the since-cursor to just before the newest HRV epoch we hold
# (not to the newest vitals point). Routine passes use the vitals cursor —
# "since last we've seen", smallest polite request.
HRV_PASS_INTERVAL_S = 90
HRV_LOOKBACK_S = 600
# Blank live readings older than this (a reading from 5 minutes ago has no
# bearing on now).
STALE_S = 180


class EmfitQsCoordinator(DataUpdateCoordinator[None]):
    """Owns the cloud polling loop and the rolling vitals buffer."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: EmfitCloudClient,
        device_id: str,
        poll_interval: int,
        buffer_window_s: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {device_id}",
            update_interval=timedelta(seconds=poll_interval),
        )
        self.entry = entry
        self.client = client
        self.device_id = device_id
        self.buffer_window_s = buffer_window_s

        # t_ms -> {"hr": int|None, "rr": float|None, "mv": int|None}
        self._points: dict[int, dict[str, Any]] = {}
        # t_ms -> {"rmssd":, "lfHf":, "lfPct":, "hfPct":}
        self._hrv: dict[int, dict[str, Any]] = {}
        self._cursor_s: int | None = None  # unix seconds, newest vitals ts seen
        self._hrv_cursor_s: int | None = None  # newest HRV epoch ts seen
        self._last_hrv_pass_s: float = 0.0  # monotonic-ish wall time of last deep pass
        self.presence: dict[str, Any] = {"isPresent": None, "fromMs": None}

    # ------------------------------------------------------------------ poll

    async def _async_update_data(self) -> None:
        now_s = int(time.time())
        window_floor_s = now_s - self.buffer_window_s

        if self._cursor_s is None:
            since_s = window_floor_s  # cold start: fill the whole buffer
        else:
            since_s = self._cursor_s  # routine: since last we've seen
            if now_s - self._last_hrv_pass_s >= HRV_PASS_INTERVAL_S:
                # Deep pass: rewind to the last HRV epoch so late-backfilled
                # epochs get picked up; dedupe absorbs the overlap.
                hrv_base_s = self._hrv_cursor_s if self._hrv_cursor_s else now_s
                since_s = min(since_s, hrv_base_s - HRV_LOOKBACK_S)
                self._last_hrv_pass_s = now_s
            since_s = max(since_s, window_floor_s)

        try:
            status = await self.client.async_get(f"device/status/{self.device_id}")
            try:
                monitor = await self.client.async_get(
                    f"monitor/{self.device_id}/since/{since_s}"
                )
            except EmfitApiError as err:
                # /since answers HTTP 400 "Incorrect params" for as long as
                # nobody is on the mat (measured on one device over 7 days:
                # 311 such 400s, and the presence entity read "off" for 0.1 h
                # against 83 h unavailable — every empty-bed stretch). That is
                # "no session", not a failure: keep the buffer, report absent.
                # A 400 while the mat says present is still an error.
                if err.status == 400 and not _says_present(status):
                    monitor = None
                else:
                    raise
        except EmfitAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EmfitApiError as err:
            raise UpdateFailed(str(err)) from err

        self._ingest_monitor(monitor)
        self._ingest_status(status)
        self._trim()

        self.hass.bus.async_fire(
            EVENT_DATA_UPDATED, {"entry_id": self.entry.entry_id}
        )

    def _ingest_monitor(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        for dp in payload.get("measured_datapoints") or []:
            # Tuple-array shape: [ts_unix_sec, hr, rr, mv, ...]
            if not isinstance(dp, (list, tuple)) or len(dp) < 4:
                continue
            ts_s = _as_int(dp[0])
            if ts_s is None:
                continue
            self._points[ts_s * 1000] = {
                "hr": _as_int(dp[1]),
                "rr": _as_float(dp[2]),
                "mv": _as_int(dp[3]),
            }
            if self._cursor_s is None or ts_s > self._cursor_s:
                self._cursor_s = ts_s
        for ep in payload.get("hrv_epochs") or []:
            # [ts_unix_sec, rmssd, metric2, lf_pct, hf_pct]
            if not isinstance(ep, (list, tuple)) or len(ep) < 5:
                continue
            ts_s = _as_int(ep[0])
            if ts_s is None:
                continue
            lf, hf = _as_float(ep[3]), _as_float(ep[4])
            self._hrv[ts_s * 1000] = {
                "rmssd": _as_float(ep[1]),
                "lfHf": (lf / hf) if lf is not None and hf else None,
                "lfPct": lf,
                "hfPct": hf,
            }
            if self._hrv_cursor_s is None or ts_s > self._hrv_cursor_s:
                self._hrv_cursor_s = ts_s

    def _ingest_status(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        desc = payload.get("description")
        self.presence = {
            "isPresent": desc.lower() == "present"
            if isinstance(desc, str)
            else None,
            "fromMs": _as_int(payload.get("from")),
        }

    def _trim(self) -> None:
        floor_ms = (int(time.time()) - self.buffer_window_s) * 1000
        self._points = {t: v for t, v in self._points.items() if t >= floor_ms}
        self._hrv = {t: v for t, v in self._hrv.items() if t >= floor_ms}

    # ------------------------------------------------------- entity accessors

    def _latest_fresh_point(self) -> dict[str, Any] | None:
        if not self._points:
            return None
        t = max(self._points)
        if time.time() * 1000 - t > STALE_S * 1000:
            return None
        return self._points[t]

    @property
    def heart_rate(self) -> int | None:
        p = self._latest_fresh_point()
        return p["hr"] if p else None

    @property
    def respiratory_rate(self) -> float | None:
        p = self._latest_fresh_point()
        return p["rr"] if p else None

    @property
    def activity(self) -> int | None:
        p = self._latest_fresh_point()
        return p["mv"] if p else None

    @property
    def rmssd(self) -> float | None:
        if not self._hrv:
            return None
        t = max(self._hrv)
        # HRV epochs are sparse (~90s-3min); allow a wider freshness window.
        if time.time() * 1000 - t > 10 * 60 * 1000:
            return None
        return self._hrv[t]["rmssd"]

    @property
    def is_present(self) -> bool | None:
        return self.presence.get("isPresent")

    # ------------------------------------------------------------ card payload

    def history_payload(self, since_ms: int | None = None) -> dict[str, Any]:
        floor = since_ms or 0
        return {
            "points": [
                {"t": t, **v} for t, v in sorted(self._points.items()) if t > floor
            ],
            "hrv": [
                {"t": t, **v} for t, v in sorted(self._hrv.items()) if t > floor
            ],
            "presence": self.presence,
            "windowMs": self.buffer_window_s * 1000,
        }


def _says_present(status: Any) -> bool:
    desc = status.get("description") if isinstance(status, dict) else None
    return isinstance(desc, str) and desc.lower() == "present"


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

"""One coordinator per mat, fed by the Emfit cloud, the local push, or both.

Cloud (polled; each refresh makes two GETs):
  /device/status/{device}           -> {description: "present"|..., from: unixMs}
  /monitor/{device}/since/{cursor}  -> measured_datapoints [[ts,hr,rr,mv],...]
                                       hrv_epochs [[ts,rmssd,_,lf%,hf%],...]
                                       (HTTP 400 while nobody is on the mat)
Local (pushed): see local.py.

How the two combine when both are configured (measured on one device over
three October nights, cloud period files vs the local JSONL):
  - cloud points come every 4 s, local readings every 20 s; they do NOT share
    timestamps (6-7% coincide, about chance for a 4 s grid);
  - HR is the same estimate (same value 76-80% of the time within 4 s, median
    difference 0); RR differs by a few tenths; ACTIVITY IS A DIFFERENT
    MEASURE on the two paths and is never mixed;
  - the cloud has its own gaps of up to 120 s.
So the card's "auto" history is the cloud's points, plus local readings
where the cloud has none: in its gaps (fill) and past its newest point
(provisional: replaced once the cloud catches up). Entity values take the
newest fresh reading, and say which source it came from.

A rolling in-memory buffer (buffer_window_s) is served to the card over a
websocket command; an event on the HA bus tells open cards to fetch the tail.
"""

from __future__ import annotations

import bisect
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EmfitApiError, EmfitAuthError, EmfitCloudClient
from .const import DOMAIN
from .local import EmfitLocalFeed

_LOGGER = logging.getLogger(__name__)

EVENT_DATA_UPDATED = f"{DOMAIN}_data_updated"

# HRV epochs land late and BACKFILL on the cloud side, so a periodic deep
# pass rewinds the since-cursor to just before the newest HRV epoch we hold
# (not to the newest vitals point). Routine passes use the vitals cursor —
# "since last we've seen", smallest polite request.
HRV_PASS_INTERVAL_S = 90
HRV_LOOKBACK_S = 600
# How long the newest real RMSSD value is shown before it counts as stale.
# Real values can be 6 min apart and arrive about 4 min late, so 10 min would
# still blank between them.
HRV_HOLD_S = 900
# Blank cloud readings older than this (a reading from 5 minutes ago has no
# bearing on now).
STALE_S = 180
# A local reading counts as filling a cloud gap when no cloud point is
# within this distance (3 cloud ticks).
FILL_GAP_MS = 12_000

# While the bed is empty and /since has answered 400, try it again only this
# often (instead of on every poll).
NO_SESSION_REPROBE_S = 600

SOURCE_CLOUD = "cloud"
SOURCE_LOCAL = "local"


class EmfitQsCoordinator(DataUpdateCoordinator[None]):
    """Owns the cloud polling loop (if any), the local feed (if any), and the
    rolling vitals buffer."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: EmfitCloudClient | None,
        device_id: str,
        poll_interval: int,
        buffer_window_s: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            # Explicit entry: the ContextVar fallback breaks in HA 2026.8.
            config_entry=entry,
            name=f"{DOMAIN} {device_id}",
            update_interval=timedelta(seconds=poll_interval) if client else None,
        )
        self.entry = entry
        self.client = client
        self.device_id = device_id
        self.buffer_window_s = buffer_window_s
        self.local: EmfitLocalFeed | None = None

        # t_ms -> {"hr": int|None, "rr": float|None, "mv": int|None}
        self._points: dict[int, dict[str, Any]] = {}
        # t_ms -> {"rmssd":, "lfHf":, "lfPct":, "hfPct":}
        self._hrv: dict[int, dict[str, Any]] = {}
        self._cursor_s: int | None = None  # unix seconds, newest vitals ts seen
        self._hrv_cursor_s: int | None = None  # newest HRV epoch ts seen
        self._last_hrv_pass_s: float = 0.0  # monotonic-ish wall time of last deep pass
        self._cloud_presence: dict[str, Any] = {"isPresent": None, "fromMs": None}
        # True once /since has answered 400 for the current empty-bed stretch;
        # cleared when the mat says present again. See _async_update_data.
        self._no_session = False
        self._no_session_probe_s = 0  # wall time of the 400 that set it
        if client is None:
            self.last_update_success = False  # local only: nothing yet

    @property
    def has_cloud(self) -> bool:
        return self.client is not None

    @property
    def has_local(self) -> bool:
        return self.local is not None

    @callback
    def attach_local(self, feed: EmfitLocalFeed) -> None:
        self.local = feed

    @callback
    def on_local_update(self) -> None:
        """Called by the local feed on each push and when it goes stale.

        async_update_listeners, not async_set_updated_data: the latter
        reschedules the next cloud poll, and pushes every 20 s would keep a
        30 s poll from ever running."""
        if not self.has_cloud:
            self.last_update_success = bool(self.local and self.local.alive)
        self.hass.bus.async_fire(EVENT_DATA_UPDATED, {"entry_id": self.entry.entry_id})
        self.async_update_listeners()

    @property
    def available(self) -> bool:
        cloud_ok = self.has_cloud and self.last_update_success
        local_ok = self.has_local and self.local.alive
        return bool(cloud_ok or local_ok)

    # ------------------------------------------------------------------ poll

    async def _async_update_data(self) -> None:
        if self.client is None:
            return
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
            present = _says_present(status)
            if present or now_s - self._no_session_probe_s >= NO_SESSION_REPROBE_S:
                self._no_session = False
            if self._no_session:
                # Empty bed, and /since has already said so: don't ask again
                # until the mat reports someone present. Otherwise every poll
                # of every empty bed is a request Emfit has to answer with 400.
                # It is still tried every NO_SESSION_REPROBE_S, so a status
                # wording we don't recognise can't hide an occupied bed for long.
                monitor = None
            else:
                try:
                    monitor = await self.client.async_get(
                        f"monitor/{self.device_id}/since/{since_s}"
                    )
                except EmfitApiError as err:
                    # /since answers HTTP 400 "Incorrect params" for as long as
                    # nobody is on the mat (measured on one device over 7 days:
                    # 311 such 400s, and the presence entity read "off" for
                    # 0.1 h against 83 h unavailable — every empty-bed stretch).
                    # That is "no session", not a failure: keep the buffer,
                    # report absent, and ask only every NO_SESSION_REPROBE_S
                    # until presence returns (the first 400 of a stretch is kept, so points that
                    # arrive just after the person gets up are still fetched).
                    # A 400 while the mat says present is still an error.
                    if err.status == 400 and not present:
                        monitor = None
                        self._no_session = True
                        self._no_session_probe_s = now_s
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
        self._cloud_presence = {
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

    def _cloud_fresh(self) -> tuple[int, dict[str, Any]] | None:
        if not self._points:
            return None
        t = max(self._points)
        if time.time() * 1000 - t > STALE_S * 1000:
            return None
        return t, self._points[t]

    def _newest(self, key: str) -> tuple[Any, str | None]:
        """Newest fresh value of hr/rr across sources, with its source.

        Emfit often leaves one epoch's hr or rr empty (movement, a weak
        signal). An empty newest point does not blank the sensor: the newest
        NON-empty value still inside each source's freshness window is used.
        Only when nothing fresh remains does the sensor become unknown.
        """
        best_t, best_v, best_src = None, None, None
        if self._points:
            floor = time.time() * 1000 - STALE_S * 1000
            for t in sorted(self._points, reverse=True):
                if t < floor:
                    break
                v = self._points[t].get(key)
                if v is not None:
                    best_t, best_v, best_src = t, v, SOURCE_CLOUD
                    break
        local = self.local
        if local and local.alive and local.reading_t_ms is not None:
            floor = local.reading_t_ms - local.stale_s * 1000
            for t in sorted(local.points, reverse=True):
                if t < floor:
                    break
                lv = local.points[t].get(key)
                if lv is not None:
                    if best_t is None or t >= best_t:
                        best_v, best_src = lv, SOURCE_LOCAL
                    break
        return best_v, best_src

    @property
    def heart_rate(self) -> int | None:
        return self._newest("hr")[0]

    @property
    def respiratory_rate(self) -> float | None:
        return self._newest("rr")[0]

    @property
    def activity_source(self) -> str:
        # Activity is a different measure on the two paths: one source only.
        return SOURCE_CLOUD if self.has_cloud else SOURCE_LOCAL

    @property
    def activity(self) -> int | None:
        if self.has_cloud:
            c = self._cloud_fresh()
            return c[1]["mv"] if c else None
        return self.local.fresh("activity_level_estimate") if self.local else None

    def source_of(self, key: str) -> str | None:
        if key in ("heart_rate", "respiratory_rate"):
            return self._newest("hr" if key == "heart_rate" else "rr")[1]
        if key == "activity":
            return self.activity_source if self.activity is not None else None
        if key == "rmssd":
            return SOURCE_CLOUD if self.rmssd is not None else None
        if key == "bed_presence":
            return SOURCE_LOCAL if self.has_local and self.local.alive else (
                SOURCE_CLOUD if self.has_cloud else None
            )
        return SOURCE_LOCAL

    def _newest_hrv(self) -> tuple[int, float] | None:
        """(stamp ms, RMSSD) of the newest HRV epoch that has a value.

        Emfit sends some epochs with no RMSSD (it could not compute one for
        that stretch). Those are skipped, so the last real value is held
        instead of the sensor going unknown between real ones. HRV epochs
        are sparse (~3 min) and arrive minutes late, so the freshness window
        is wider than for vitals."""
        floor = time.time() * 1000 - HRV_HOLD_S * 1000
        for t in sorted(self._hrv, reverse=True):
            if t < floor:
                break
            value = self._hrv[t]["rmssd"]
            if value is not None:
                return t, value
        return None

    @property
    def rmssd(self) -> float | None:
        newest = self._newest_hrv()
        return newest[1] if newest else None

    @property
    def rmssd_measured_at(self) -> datetime | None:
        """The time Emfit stamped the held RMSSD value with."""
        newest = self._newest_hrv()
        if newest is None:
            return None
        return datetime.fromtimestamp(newest[0] / 1000, tz=timezone.utc)

    @property
    def presence(self) -> dict[str, Any]:
        """Local while its feed is alive (it is the faster witness), else cloud.
        Local's start time is unknown for the state in force when HA started;
        borrow the cloud's when both agree on the state."""
        if self.local and self.local.alive:
            p = dict(self.local.presence)
            cp = self._cloud_presence
            if p["fromMs"] is None and cp["isPresent"] == p["isPresent"]:
                p["fromMs"] = cp["fromMs"]
            return p
        if self.has_cloud:
            return self._cloud_presence
        return {"isPresent": None, "fromMs": None}

    @property
    def is_present(self) -> bool | None:
        return self.presence.get("isPresent")

    @property
    def sleep_state(self) -> str | None:
        v = self.local.fresh("sleep_state_estimate") if self.local else None
        return v if isinstance(v, str) else None

    @property
    def heart_rate_status(self) -> str | None:
        v = self.local.fresh("heart_rate_status") if self.local else None
        return v if isinstance(v, str) else None

    @property
    def intention_to_leave_bed(self) -> bool | None:
        v = self.local.fresh("intention_to_leave_bed") if self.local else None
        return v if isinstance(v, bool) else None

    # ------------------------------------------------------------ card payload

    def history_payload(
        self,
        since_ms: int | None = None,
        source: str = "auto",
        bed_since_ms: int | None = None,
        hrv_since_ms: int | None = None,
    ) -> dict[str, Any]:
        """Card payload. `source`: auto | cloud | local.

        `bed` = the local feed's in_bed samples (every reading, empty bed
        included) after bed_since_ms, for the card's presence strip. It has
        its own cursor: while the bed is empty there are no vitals, so the
        vitals cursor would stand still and resend hours of samples.

        `hrv` has its own cursor too, hrv_since_ms: Emfit publishes an HRV
        epoch minutes after the time it is stamped with, so by then the
        vitals cursor is already past it and would skip it. Without
        hrv_since_ms (older cards) the vitals cursor is used.

        auto with both feeds: cloud points + local fill (confirmed), and local
        readings past the newest cloud point (provisional). Provisional points
        are always sent in full, whatever since_ms says, and the card replaces
        its provisional tail with them on every fetch."""
        floor = since_ms or 0
        hrv_floor = floor if hrv_since_ms is None else hrv_since_ms
        cloud = self._points if self.has_cloud else {}
        local = self.local.points if self.local else {}
        # Branch on which feeds are CONFIGURED, not on which happen to hold
        # data: a both-entry with an empty cloud buffer (empty bed) must still
        # treat local readings as provisional, or they would stick in the card.
        if source == "cloud" or (source == "auto" and not self.has_local):
            confirmed = {t: dict(v, src=SOURCE_CLOUD) for t, v in cloud.items()}
            provisional: dict[int, dict[str, Any]] = {}
        elif source == "local" or (source == "auto" and not self.has_cloud):
            confirmed = {t: dict(v, src=SOURCE_LOCAL) for t, v in local.items()}
            provisional = {}
        else:
            confirmed, provisional = _merge(cloud, local)
        prov_from = min(provisional) if provisional else None
        return {
            "points": [
                {"t": t, **v}
                for t, v in sorted(confirmed.items())
                if t > floor
            ]
            + [{"t": t, **v} for t, v in sorted(provisional.items())],
            "provisionalFromMs": prov_from,
            "bed": [
                {"t": t, "in": v}
                for t, v in sorted(self.local.bed.items())
                if t > (bed_since_ms or 0)
            ]
            if self.local and source != "cloud"
            else [],
            "hrv": [
                {"t": t, **v}
                for t, v in sorted(self._hrv.items())
                if t > hrv_floor
            ]
            if source != "local"
            else [],
            "presence": self.presence,
            "windowMs": self.buffer_window_s * 1000,
        }


def _merge(
    cloud: dict[int, dict[str, Any]], local: dict[int, dict[str, Any]]
) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    """Cloud points, plus local readings where the cloud has none. Local
    activity is dropped (different measure). Returns (confirmed, provisional)."""
    confirmed = {t: dict(v, src=SOURCE_CLOUD) for t, v in cloud.items()}
    provisional: dict[int, dict[str, Any]] = {}
    cloud_ts = sorted(cloud)
    newest = cloud_ts[-1] if cloud_ts else None
    for t, v in local.items():
        if v["hr"] is None and v["rr"] is None:
            continue  # nothing to add once activity is dropped
        pt = {"hr": v["hr"], "rr": v["rr"], "mv": None, "src": SOURCE_LOCAL}
        if newest is None or t > newest:
            provisional[t] = pt
            continue
        i = bisect.bisect_left(cloud_ts, t)
        near = min(
            (abs(cloud_ts[j] - t) for j in (i - 1, i) if 0 <= j < len(cloud_ts)),
            default=None,
        )
        if near is None or near > FILL_GAP_MS:
            confirmed[t] = pt
    return confirmed, provisional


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

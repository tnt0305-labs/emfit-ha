"""One-time import of past Emfit sleep periods, polite to Emfit and to users.

Emfit (2026-12-03) is fine with an optional one-time history import.
Etiquette built in:
- One request at a time, HISTORY_PAUSE_S apart plus jitter; honest User-Agent.
- Never fetches a period already archived (resumable, no repeats).
- Backs off on 429/5xx (Retry-After honoured), pauses after repeated
  failures, stops at once if the login is rejected.
- Window capped by the archive retention, so nothing is downloaded only to
  be deleted again.
- Runs in the background, reports progress on a diagnostic sensor, resumes
  after a restart, and imports the values into HA's long-term statistics so
  trend graphs start with the user's history.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from functools import partial
import json
import logging
import random
import time
from typing import Any

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store

from .api import EmfitApiError, EmfitAuthError
from .const import (
    CONF_REPORT_RETENTION_DAYS,
    DEFAULT_REPORT_RETENTION_DAYS,
    DOMAIN,
    HISTORY_BACKOFF_S,
    HISTORY_JITTER_S,
    HISTORY_PAUSE_S,
)
from .report_state import publish_report
from .sleep_report import (
    ReportValidationError,
    archived_period_ids,
    archived_period_values,
    compress_legacy_archives,
    select_history_periods,
    validate_device_id,
    write_report,
)

_LOGGER = logging.getLogger(__name__)
HISTORY_KEY = f"{DOMAIN}_history"
STATS_RETRY_S = 65 * 60  # HA compiles statistics hourly
STATS_RETRIES = 6


def history_signal(entry_id: str) -> str:
    return f"{DOMAIN}_history_{entry_id}"


def get_history(hass: HomeAssistant, entry_id: str) -> "EmfitHistoryImport | None":
    return hass.data.get(HISTORY_KEY, {}).get(entry_id)


class _Skip(Exception):
    """This period can't be fetched (e.g. 404); count it and move on."""


class _Pause(Exception):
    """Emfit keeps failing; stop for now and resume later."""


class EmfitHistoryImport:
    """Per-entry history import job, with its state kept in HA storage."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.history_{entry.entry_id}")
        self.state: dict[str, Any] = {"status": "never"}
        self._task: asyncio.Task | None = None
        self._unsub_stats = None
        self._stats_tries = 0

    # -------------------------------------------------------------- state

    async def async_load(self) -> None:
        self.state = await self._store.async_load() or {"status": "never"}
        if self.state.get("status") == "running":
            self.state["status"] = "paused"  # it was interrupted by a restart

    @callback
    def _update(self, **changes: Any) -> None:
        self.state.update(changes, updated=datetime.now(timezone.utc).isoformat())
        self._store.async_delay_save(lambda: dict(self.state), 5)
        async_dispatcher_send(self.hass, history_signal(self.entry.entry_id))

    @property
    def retention_days(self) -> int:
        return int(self.entry.options.get(
            CONF_REPORT_RETENTION_DAYS, DEFAULT_REPORT_RETENTION_DAYS
        ))

    # ------------------------------------------------------------ control

    @callback
    def async_start(self, days: int) -> None:
        """(Re)start an import of periods that ended in the last `days` days."""
        self.async_cancel()
        capped = min(days, self.retention_days) if self.retention_days > 0 else days
        self._stats_tries = 0
        self._update(
            status="running", days=capped, requested_days=days, total=None, done=0,
            saved=0, skipped=0, failed=0, statistics="pending",
            message="Starting",
        )
        self._task = self.entry.async_create_background_task(
            self.hass, self._async_run(), f"{DOMAIN} history import"
        )

    @callback
    def async_resume_if_needed(self) -> None:
        """After a restart, pick up an import that hadn't finished."""
        if self.state.get("status") == "paused" and self.state.get("days"):
            self._update(message="Resuming after a restart")
            self.async_start(int(self.state.get("requested_days") or self.state["days"]))
        elif self.state.get("statistics") == "waiting":
            self._schedule_statistics()

    async def async_shutdown(self) -> None:
        """Entry unload/reload: stop, and save state now (a running import
        is saved as paused, so the reloaded entry resumes it)."""
        self.async_cancel()
        state = dict(self.state)
        if state.get("status") == "running":
            state["status"] = "paused"
        await self._store.async_save(state)

    @callback
    def async_cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None
        if self._unsub_stats:
            self._unsub_stats()
            self._unsub_stats = None

    # ---------------------------------------------------------------- run

    async def _async_run(self) -> None:
        try:
            await self._async_import()
        except asyncio.CancelledError:
            raise
        except EmfitAuthError:
            self._update(status="stopped", message="Emfit rejected the login; check the account")
        except _Pause as err:
            self._update(status="paused", message=f"Paused: {err}. It resumes after a restart, "
                         "or run the import action again.")
        except Exception:  # noqa: BLE001 - never let a background job die silently
            _LOGGER.exception("Emfit history import failed")
            self._update(status="stopped", message="Stopped by an unexpected error (see the log)")

    async def _async_import(self) -> None:
        hass, coord = self.hass, self.coordinator
        device = validate_device_id(coord.device_id)
        cfg = hass.config.config_dir

        # 1. The latest period: fills the sensors now, and carries the index
        #    of all past periods (navigation_data).
        self._update(message="Fetching the latest report")
        latest = await self._get(f"presence/{device}/latest")
        result = await self._save(latest, device, f"presence/{device}/latest", None)
        publish_report(hass, self.entry.entry_id, result)

        # 2. Which past periods are missing (newest first).
        archived = await hass.async_add_executor_job(archived_period_ids, cfg, device)
        todo = select_history_periods(
            latest.get("navigation_data"), latest.get("id"), archived,
            time.time(), int(self.state["days"]),
        )
        self._update(total=len(todo), message=f"{len(todo)} past periods to fetch")

        # 3. Fetch them, politely.
        for entry in todo:
            await asyncio.sleep(HISTORY_PAUSE_S + random.uniform(0, HISTORY_JITTER_S))
            path = f"presence/{device}/{entry['id']}"
            try:
                payload = await self._get(path)
                if not isinstance(payload, dict) or payload.get("id") != entry["id"]:
                    raise ReportValidationError("response does not match the requested period")
                saved = await self._save(payload, device, path, float(entry["to"]))
                key = "saved" if saved["result"] == "saved" else "skipped"
            except _Skip:
                key = "skipped"
            except (ReportValidationError, OSError, ValueError, TypeError) as err:
                _LOGGER.warning("Emfit history: period %s not archived: %s", str(entry["id"])[:8], err)
                key = "failed"
            self._update(done=self.state["done"] + 1, **{key: self.state[key] + 1},
                         message=f"{self.state['done'] + 1} of {len(todo)}")

        self._update(status="done", message=self._summary())
        self._notify()

        # 4. Long-term statistics, so trend graphs include the history.
        await self._async_statistics()

    def _summary(self) -> str:
        s = self.state
        if not s.get("total"):
            return (f"Nothing new to import: every sleep report from the last "
                    f"{s.get('days')} days is already saved")
        text = (f"Imported {s.get('saved', 0)} past sleep reports from the last "
                f"{s.get('days')} days")
        extra = [f"{s[k]} {label}" for k, label in (("skipped", "skipped"), ("failed", "failed"))
                 if s.get(k)]
        return text + (f" ({', '.join(extra)})" if extra else "")

    @callback
    def _notify(self) -> None:
        persistent_notification.async_create(
            self.hass,
            self._summary() + ". To import further back, run the action "
            "*Emfit QS: Import sleep history* with more days.",
            title="Emfit QS sleep history",
            notification_id=f"{DOMAIN}_{self.entry.entry_id}_history",
        )

    async def _get(self, path: str) -> Any:
        """One GET, with backoff on rate limits and server/network trouble."""
        client = self.coordinator.client
        for attempt in range(len(HISTORY_BACKOFF_S) + 1):
            try:
                return await client.async_get(path)
            except EmfitAuthError:
                raise
            except EmfitApiError as err:
                if err.status in (400, 403, 404, 410):
                    raise _Skip from err
                wait = err.retry_after or (
                    HISTORY_BACKOFF_S[attempt] if attempt < len(HISTORY_BACKOFF_S) else 0
                )
                reason = f"HTTP {err.status}" if err.status else "network error"
            except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError):
                wait = HISTORY_BACKOFF_S[attempt] if attempt < len(HISTORY_BACKOFF_S) else 0
                reason = "network error"
            if attempt == len(HISTORY_BACKOFF_S):
                raise _Pause(f"Emfit kept failing ({reason})")
            wait = min(float(wait), 3600.0)
            self._update(message=f"Emfit busy ({reason}); waiting {int(wait)} s")
            await asyncio.sleep(wait)
        raise _Pause("Emfit kept failing")

    async def _save(self, payload: Any, device: str, path: str, mtime: float | None) -> dict:
        return await self.hass.async_add_executor_job(
            partial(
                write_report, self.hass.config.config_dir, payload, device,
                datetime.now(timezone.utc).isoformat(), self.retention_days,
                endpoint=path, mtime=mtime,
            )
        )

    # --------------------------------------------------------- statistics

    @callback
    def _schedule_statistics(self) -> None:
        if self._stats_tries >= STATS_RETRIES:
            self._update(statistics="gave up waiting for HA's first statistics")
            return

        async def _later(_now: Any) -> None:
            self._unsub_stats = None
            await self._async_statistics()

        self._unsub_stats = async_call_later(self.hass, STATS_RETRY_S, _later)

    async def _async_statistics(self) -> None:
        self._stats_tries += 1
        try:
            outcome = await async_import_report_statistics(
                self.hass, self.coordinator.device_id
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Emfit history: statistics import failed")
            self._update(statistics="failed (see the log)")
            return
        if outcome is None:
            # A fresh install: HA hasn't compiled statistics for the report
            # sensors yet (hourly). Try again later.
            self._update(statistics="waiting")
            self._schedule_statistics()
        else:
            self._update(statistics=outcome)


async def async_import_report_statistics(hass: HomeAssistant, device_id: str) -> str | None:
    """Add archived periods to the report sensors' long-term statistics.

    One hourly row at the hour of each period's END, mean = min = max = the
    value the sensor showed for that period (same conversion as sensor.py).
    Only hours BEFORE HA's own first row for each sensor are written, so HA's
    rows are never overwritten. Returns None while HA has no statistics yet.
    """
    if "recorder" not in hass.config.components:
        return "skipped (recorder not loaded)"
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import (
        async_import_statistics,
        get_metadata,
        statistics_during_period,
    )

    from .sensor import _REPORT_METRICS  # (key, name, icon, unit, divisor, decimals)

    registry = er.async_get(hass)
    conv: dict[str, tuple[str, float, int]] = {}
    for key, _name, _icon, _unit, divisor, decimals in _REPORT_METRICS:
        eid = registry.async_get_entity_id("sensor", DOMAIN, f"{device_id}_sleep_report_{key}")
        if eid:
            conv[key] = (eid, divisor, decimals)
    if not conv:
        return None
    ids = {eid for eid, _d, _p in conv.values()}
    recorder = get_instance(hass)
    meta = await recorder.async_add_executor_job(partial(get_metadata, hass, statistic_ids=ids))
    if not meta:
        return None
    rows = await recorder.async_add_executor_job(
        statistics_during_period, hass, datetime(2000, 1, 1, tzinfo=timezone.utc), None,
        set(meta), "hour", None, {"mean"},
    )
    # Never write into the current hour: HA's own first row may land there.
    now = (time.time() // 3600) * 3600
    first = {sid: min(r[0]["start"], now) if r else now for sid, r in rows.items()}
    periods = await hass.async_add_executor_job(
        archived_period_values, hass.config.config_dir, device_id
    )
    # A sensor that has only ever been unknown (the latest period lacked that
    # field, e.g. no sleep score) has no metadata yet; HA creates it at the
    # first numeric state. Give such sensors metadata shaped like a sibling's
    # (same HA version, same fields) with their own ID, name and unit, so a
    # fresh install's trends are complete from the start.
    template = dict(next(iter(meta.values()))[1])

    written = 0
    for key, (eid, divisor, decimals) in conv.items():
        if eid not in meta:
            state = hass.states.get(eid)
            if state is None:
                continue
            md = dict(template)
            md["statistic_id"] = eid
            md["name"] = None
            unit = state.attributes.get("unit_of_measurement")
            md["unit_of_measurement"] = unit
            if "unit_class" in md:  # newer HA: copy from a sibling with the same unit
                md["unit_class"] = next(
                    (m[1].get("unit_class") for m in meta.values()
                     if m[1].get("unit_of_measurement") == unit), None)
            meta[eid] = (0, md)
        cutoff = first.get(eid, now)
        per_hour: dict[datetime, list[float]] = {}
        for end, values in periods:
            v = values.get(key)
            if v is None:
                continue
            hour = datetime.fromtimestamp(end, timezone.utc).replace(minute=0, second=0, microsecond=0)
            if hour.timestamp() >= cutoff:
                continue
            per_hour.setdefault(hour, []).append(
                round(v / divisor, decimals) if divisor != 1 else v
            )
        if not per_hour:
            continue
        stats = [
            {"start": h, "mean": sum(vs) / len(vs), "min": min(vs), "max": max(vs)}
            for h, vs in sorted(per_hour.items())
        ]
        async_import_statistics(hass, dict(meta[eid][1]), stats)
        written += len(stats)
    return f"imported {written} hourly rows" if written else "nothing older to import"


async def async_compress_legacy(hass: HomeAssistant, device_id: str) -> None:
    """Background: compress archives written by earlier versions."""
    try:
        n = await hass.async_add_executor_job(
            compress_legacy_archives, hass.config.config_dir, device_id
        )
        if n:
            _LOGGER.info("Emfit: compressed %d older sleep report archives", n)
    except (ReportValidationError, OSError) as err:
        _LOGGER.warning("Emfit: could not compress older sleep report archives: %s", err)

"""Share Emfit's archived sleep-period summaries with Home Assistant sensors.

Report values are separate from the live coordinator's stale-data rules.
Only validated, allowlisted scalar metadata is published as entity state.
The full cloud response remains in a private integration-specific archive.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import re
import stat
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .sleep_report import (
    ARCHIVE_DIRECTORY,
    MAX_ARCHIVE_BYTES,
    ReportValidationError,
    prepare_report,
    validate_device_id,
)

_LOGGER = logging.getLogger(__name__)
REPORTS_KEY = f"{DOMAIN}_sleep_report_snapshots"
EVENT_REPORT_UPDATED = f"{DOMAIN}_sleep_report_updated"
_REPORT_FILE = re.compile(r"report_([0-9a-f]{64})\.json\Z")


def get_report(hass: HomeAssistant, entry_id: str) -> dict[str, Any] | None:
    """Return the last validated snapshot for a configured Emfit device."""
    return hass.data.get(REPORTS_KEY, {}).get(entry_id)


def clear_report(hass: HomeAssistant, entry_id: str) -> None:
    """Drop the cached report when an integration entry is unloaded."""
    hass.data.get(REPORTS_KEY, {}).pop(entry_id, None)


def publish_report(hass: HomeAssistant, entry_id: str, summary: dict[str, Any]) -> None:
    """Publish a bounded metadata snapshot and notify only this device's sensors."""
    snapshot = {
        "scalars": dict(summary.get("scalars") or {}),
        "period": dict(summary.get("period") or {}),
        "period_id": summary.get("period_id"),
        "fetched_at_utc": summary.get("fetched_at_utc"),
    }
    hass.data.setdefault(REPORTS_KEY, {})[entry_id] = snapshot
    hass.bus.async_fire(EVENT_REPORT_UPDATED, {"entry_id": entry_id})


def load_latest_report(config_dir: str, device_id: str) -> dict[str, Any] | None:
    """Restore the newest captured response after HA restarts.

    Only files written by sleep_report.write_report are considered. Recheck
    their content hashes, device identity and observed API schema. A corrupt
    archive is skipped rather than preventing the integration from loading.
    This runs in HA's executor, not on its event loop.
    """
    device = validate_device_id(device_id)
    archive_root = Path(config_dir) / ARCHIVE_DIRECTORY
    if not archive_root.exists():
        return None
    if archive_root.is_symlink() or not archive_root.is_dir():
        _LOGGER.warning("Emfit sleep archive root is not a regular directory")
        return None
    directory = archive_root / device
    if not directory.exists():
        return None
    if directory.is_symlink() or not directory.is_dir():
        _LOGGER.warning("Emfit sleep archive device folder is not a regular directory")
        return None

    candidates: list[tuple[int, Path]] = []
    for path in directory.iterdir():
        if not _REPORT_FILE.fullmatch(path.name):
            continue
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_ARCHIVE_BYTES:
            candidates.append((info.st_mtime_ns, path))

    # A fresh report receives a fresh hash-named archive. Older reports never
    # overwrite it, so file creation time identifies the latest capture.
    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, path in candidates:
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "r", encoding="utf-8") as handle:
                envelope = json.load(handle)
            if not isinstance(envelope, dict) or envelope.get("schema_version") != 1:
                continue
            source = envelope.get("source")
            payload = envelope.get("response")
            if not isinstance(source, dict) or source.get("device_id") != device:
                continue
            if not isinstance(payload, dict):
                continue
            canonical = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, allow_nan=False,
                separators=(",", ":"),
            )
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if path.name != f"report_{digest}.json":
                continue
            if envelope.get("payload_sha256") != digest:
                continue
            return prepare_report(payload, device, source.get("fetched_at_utc"))
        except (OSError, UnicodeError, ValueError, TypeError, OverflowError,
                RecursionError, ReportValidationError):
            _LOGGER.warning("Skipping an unreadable Emfit sleep report archive")
    return None
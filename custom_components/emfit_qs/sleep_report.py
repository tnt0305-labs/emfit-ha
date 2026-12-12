"""Private, lossless capture of an Emfit cloud sleep-period response.

The cloud computes scores, stages and recovery metrics. No sleep scoring
or finality inference happens here. An archived period may be unfinished
or updated by Emfit later; changed versions are retained separately.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from datetime import datetime, timedelta
from typing import Any


ARCHIVE_DIRECTORY = "emfit_qs_reports"
MAX_REPORT_BYTES = 50 * 1024 * 1024
# Archive envelope adds a small amount of metadata to the raw payload.
MAX_ARCHIVE_BYTES = MAX_REPORT_BYTES + 64 * 1024


class ReportValidationError(ValueError):
    """The request or response is not suitable for a report capture."""


_DEVICE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")
_PERIOD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_DATE_TEXT = re.compile(r"[0-9TtZz:+.\- /]{0,64}\Z")
_IDENTITY_FIELDS = ("id", "object_id", "device_id")
_TIME_FIELDS = (
    "from_utc", "to_utc", "time_start", "time_end",
    "time_start_gmt_offset", "time_user_gmt_offset",
)
_NUMERIC_FIELDS = (
    "time_duration", "sleep_duration", "sleep_onset_duration",
    "sleep_awakenings", "time_in_bed_duration", "sleep_efficiency",
    "sleep_score", "sleep_score_2", "bed_exit_count", "bed_exit_duration",
    "tossnturn_count", "hrv_rmssd_morning", "hrv_rmssd_evening",
    "hrv_recovery_total", "hrv_recovery_ratio", "hrv_recovery_rate",
    "hrv_recovery_integrated", "hrv_lf", "hrv_hf", "hrv_qual1", "hrv_qual2",
) + tuple(
    f"sleep_class_{stage}_{measure}"
    for stage in ("awake", "light", "deep", "rem")
    for measure in ("duration", "percent")
) + tuple(
    f"measured_{metric}_{measure}"
    for metric in ("hr", "rr", "activity", "rmssd")
    for measure in ("avg", "min", "max")
)
# Fields where Emfit sends 0 for a value it has not calculated (yet): a
# report fetched soon after the period ends has HRV 0 ms and efficiency 0
# until processing completes. None of them can really be 0 for a person in
# bed, so 0 is read as "not available", never shown or charted as a
# measurement. The archive keeps Emfit's response unchanged.
_ZERO_MEANS_MISSING = frozenset(
    ("sleep_efficiency", "hrv_rmssd_morning", "hrv_rmssd_evening")
    + tuple(
        f"measured_{metric}_{measure}"
        for metric in ("hr", "rr", "rmssd")
        for measure in ("avg", "min", "max")
    )
)
_SERIES_FIELDS = (
    "measured_datapoints", "sleep_epoch_datapoints", "hrv_rmssd_datapoints",
    "tossnturn_datapoints", "bed_exit_periods", "navigation_data",
    "minitrend_datestamps",
)
_KNOWN_FIELDS = frozenset(
    _IDENTITY_FIELDS + _TIME_FIELDS + _NUMERIC_FIELDS + _SERIES_FIELDS
    + ("snoring_data",)
)


def validate_device_id(value: Any) -> str:
    """Return a path-safe cloud device identifier."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ReportValidationError("Cloud device ID must be a string or integer")
    result = str(value)
    if not _DEVICE_ID.fullmatch(result):
        raise ReportValidationError("Cloud device ID contains unsupported characters")
    return result


def _validate_fetch_time(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 64:
        raise ReportValidationError("Fetch time must be an ISO timestamp in UTC")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as err:
        raise ReportValidationError("Fetch time must be an ISO timestamp in UTC") from err
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ReportValidationError("Fetch time must be an ISO timestamp in UTC")
    return value


def _is_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def report_value(key: str, value: Any) -> Any:
    """A report field as a value to show: None when it is missing, not a
    number, or a 0 that means Emfit has not calculated it."""
    if not _is_number(value):
        return None
    if value == 0 and key in _ZERO_MEANS_MISSING:
        return None
    return value


def _safe_identity(value: Any) -> bool:
    return value is None or (
        isinstance(value, int) and not isinstance(value, bool) and value >= 0
    ) or (isinstance(value, str) and bool(_PERIOD_ID.fullmatch(value)))


def _safe_time(value: Any) -> bool:
    return value is None or _is_number(value) or (
        isinstance(value, str) and bool(_DATE_TEXT.fullmatch(value))
    )


def _shape(value: Any, *, present: bool, count_object: bool = False) -> dict[str, Any]:
    """Describe a series without exposing its contents in the action response."""
    if not present:
        kind = "missing"
    elif value is None:
        kind = "null"
    elif isinstance(value, list):
        kind = "list"
    elif isinstance(value, dict):
        kind = "object"
    elif isinstance(value, bool):
        kind = "boolean"
    elif _is_number(value):
        kind = "number"
    elif isinstance(value, str):
        kind = "string"
    else:
        kind = "unsupported"
    count = len(value) if isinstance(value, list) else None
    if count_object and isinstance(value, dict):
        count = len(value)
    return {"type": kind, "count": count}


def prepare_report(
    payload: Any, device_id: str, fetched_at_utc: str
) -> dict[str, Any]:
    """Validate an observed sleep-period response and return bounded metadata.

    Values are carried through as reported by Emfit, except a 0 in a field
    Emfit leaves at 0 until it is calculated (see _ZERO_MEANS_MISSING), which
    becomes None. Missing values stay missing, and invalid values are
    indicated rather than invented.
    """
    device = validate_device_id(device_id)
    fetch_time = _validate_fetch_time(fetched_at_utc)
    if not isinstance(payload, dict) or not payload:
        raise ReportValidationError("Expected a nonempty sleep-period JSON object")
    if not all(isinstance(key, str) for key in payload):
        raise ReportValidationError("Sleep-period JSON object has invalid field names")
    if payload.get("error") or payload.get("errors") or payload.get("success") is False:
        raise ReportValidationError("Cloud response reports an error, not a sleep period")
    status = payload.get("status")
    if isinstance(status, str) and status.lower() in ("error", "failed", "failure"):
        raise ReportValidationError("Cloud response reports an error, not a sleep period")

    has_identity_or_time = any(
        key in payload and payload[key] is not None
        for key in _IDENTITY_FIELDS + ("from_utc", "to_utc", "time_start", "time_end")
    )
    has_report_data = any(key in payload for key in _NUMERIC_FIELDS + _SERIES_FIELDS)
    if not has_identity_or_time or not has_report_data:
        raise ReportValidationError(
            "Cloud response does not match the observed sleep-period schema"
        )

    reported_device = payload.get("device_id")
    if reported_device is not None:
        try:
            matched_device = validate_device_id(reported_device)
        except ReportValidationError as err:
            raise ReportValidationError("Response has an invalid cloud device ID") from err
        if matched_device != device:
            raise ReportValidationError(
                "Response cloud device ID does not match the configured device"
            )
        device_status = "matched"
    else:
        device_status = "unverified_missing"

    invalid_fields: list[str] = []
    period: dict[str, Any] = {}
    for key in _IDENTITY_FIELDS + _TIME_FIELDS:
        if key not in payload:
            continue
        value = payload[key]
        safe = _safe_identity(value) if key in _IDENTITY_FIELDS else _safe_time(value)
        period[key] = value if safe else None
        if not safe:
            invalid_fields.append(key)

    scalars: dict[str, Any] = {}
    for key in _NUMERIC_FIELDS:
        if key not in payload:
            continue
        value = payload[key]
        if value is None or _is_number(value):
            scalars[key] = report_value(key, value)
        else:
            scalars[key] = None
            invalid_fields.append(key)

    series = {
        key: _shape(payload.get(key), present=key in payload)
        for key in _SERIES_FIELDS
    }
    invalid_fields.extend(
        key for key, shape in series.items()
        if shape["type"] not in ("list", "null", "missing")
    )
    return {
        "schema_status": "report_received",
        "cloud_device_id": device,
        "device_id_status": device_status,
        "fetched_at_utc": fetch_time,
        "period_id": (
            period.get("id")
            if period.get("id") is not None
            else period.get("object_id")
        ),
        "period": period,
        "scalars": scalars,
        "series": series,
        "snoring_data": _shape(
            payload.get("snoring_data"),
            present="snoring_data" in payload,
            count_object=True,
        ),
        "recognized_fields": sorted(_KNOWN_FIELDS.intersection(payload)),
        "other_field_count": len(set(payload).difference(_KNOWN_FIELDS)),
        "invalid_fields": sorted(set(invalid_fields)),
    }


def _canonical_json(payload: Any) -> str:
    try:
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (ValueError, TypeError, OverflowError, RecursionError) as err:
        raise ReportValidationError("Response cannot be archived as finite JSON") from err


def _ensure_directory(path: Path, *, private: bool) -> None:
    """Create archive directories, without changing an existing health root."""
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
        raise ReportValidationError("Archive path contains a symlink or non-directory")
    if private:
        os.chmod(path, 0o700, follow_symlinks=False)


def read_envelope(path: Path) -> Any:
    """Read one archive file (.json or .json.gz) without following a symlink.

    The size limit applies to the DECOMPRESSED content, so a small hostile
    .gz cannot expand without bound. Raises ValueError/OSError on bad input.
    """
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as raw:
        if path.name.endswith(".gz"):
            with gzip.GzipFile(fileobj=raw, mode="rb") as unzipped:
                data = unzipped.read(MAX_ARCHIVE_BYTES + 1)
        else:
            data = raw.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("report archive exceeds the size limit")
    return json.loads(data.decode("utf-8"))


def _verify_existing(path: Path, expected_hash: str) -> bool:
    """Verify an identical capture and never follow a symlink."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ReportValidationError("Archive report path is not a regular file")
    if info.st_size > MAX_ARCHIVE_BYTES:
        raise ReportValidationError("Existing report archive exceeds the size limit")
    try:
        envelope = read_envelope(path)
    except (ValueError, OSError, EOFError, UnicodeError) as err:
        raise ReportValidationError(
            "Existing report archive is invalid; it was not overwritten"
        ) from err
    if not isinstance(envelope, dict) or "response" not in envelope:
        raise ReportValidationError(
            "Existing report archive is invalid; it was not overwritten"
        )
    actual_hash = hashlib.sha256(
        _canonical_json(envelope["response"]).encode("utf-8")
    ).hexdigest()
    if envelope.get("payload_sha256") != expected_hash or actual_hash != expected_hash:
        raise ReportValidationError(
            "Existing report archive differs; it was not overwritten"
        )
    return True


# New captures are gzip-compressed (about 4x smaller); plain .json files from
# earlier versions stay valid and are compressed once at startup.
_ARCHIVE_FILE = re.compile(r"report_([0-9a-f]{64})\.json(\.gz)?\Z")


def prune_reports(device_root: Path, keep: Path, retention_days: int, now: float) -> int:
    """Delete archived captures older than retention_days; return how many.

    Link policy: never follow. The caller has already verified device_root is
    a real directory (not a symlink). Only regular files whose names match the
    archive pattern are candidates; symlinks, directories, temp files and
    anything else are left alone. `keep` (the capture just saved or confirmed)
    is never deleted, so the latest report always survives.
    """
    if retention_days <= 0:
        return 0
    cutoff = now - retention_days * 86400
    keep_name = keep.name
    removed = 0
    with os.scandir(device_root) as entries:
        for entry in entries:
            if entry.name == keep_name or not _ARCHIVE_FILE.fullmatch(entry.name):
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                    continue
                os.unlink(entry.path)  # unlink removes the name; it never follows
                removed += 1
            except FileNotFoundError:
                continue
    return removed


def write_report(
    config_dir: str, payload: Any, device_id: str, fetched_at_utc: str,
    retention_days: int = 0, *, endpoint: str | None = None,
    mtime: float | None = None,
) -> dict[str, Any]:
    """Save complete cloud response once per content hash, privately.

    This synchronous function must run in the HA executor. Changed versions
    of a period receive a different content hash and a separate archive.
    With retention_days > 0, older captures are pruned after the save.

    `endpoint` is the API path the payload came from (default: the latest
    period). `mtime`, for a past period fetched later, dates the file at the
    period's end, so restart-restore (newest file wins) and retention treat it
    by when it happened, not by when it was downloaded.
    """
    summary = prepare_report(payload, device_id, fetched_at_utc)
    data_json = _canonical_json(payload)
    if len(data_json.encode("utf-8")) > MAX_REPORT_BYTES:
        raise ReportValidationError("Cloud report exceeds the archive size limit")
    digest = hashlib.sha256(data_json.encode("utf-8")).hexdigest()
    config = Path(config_dir)
    if not config.is_absolute() or not config.is_dir():
        raise ReportValidationError(
            "HA configuration directory must be an existing absolute directory"
        )
    config = config.resolve(strict=True)
    archive_root = config / ARCHIVE_DIRECTORY
    _ensure_directory(archive_root, private=True)
    device_root = archive_root / summary["cloud_device_id"]
    _ensure_directory(device_root, private=True)
    target = device_root / f"report_{digest}.json.gz"
    legacy = device_root / f"report_{digest}.json"
    if _verify_existing(legacy, digest):
        target, result = legacy, "already_saved"
    elif _verify_existing(target, digest):
        result = "already_saved"
    else:
        path = endpoint or f"presence/{summary['cloud_device_id']}/latest"
        envelope = {
            "schema_version": 1,
            "source": {
                "endpoint": f"https://qs-api.emfit.com/api/v1/{path}",
                "device_id": summary["cloud_device_id"],
                "fetched_at_utc": summary["fetched_at_utc"],
                "period_id": summary["period_id"],
            },
            "payload_sha256": digest,
            "response": payload,
        }
        archive_bytes = (_canonical_json(envelope) + "\n").encode("utf-8")
        _write_private_gz(device_root, target, archive_bytes, digest, mtime)
        result = "saved"
    pruned = prune_reports(device_root, target, retention_days, time.time())
    return {
        **summary,
        "result": result,
        "saved_file": str(target),
        "payload_sha256": digest,
        "pruned_reports": pruned,
    }


def _write_private_gz(
    device_root: Path, target: Path, data: bytes, digest: str, mtime: float | None
) -> None:
    """Atomically write gzip data as a private (0600) file at target."""
    fd, temporary = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=device_root)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            # mtime=0 in the gzip header: identical content -> identical bytes.
            with gzip.GzipFile(fileobj=handle, mode="wb", mtime=0) as zipped:
                zipped.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mtime is not None:
            os.utime(temporary, (mtime, mtime))
        if not _verify_existing(target, digest):
            os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def compress_legacy_archives(config_dir: str, device_id: str) -> int:
    """Rewrite earlier plain .json captures as .json.gz; return how many.

    Each file is re-verified (content hash) before and after; the original is
    removed only once its compressed copy verifies. File times are kept, so
    restore order and retention are unchanged. Symlinks are never followed.
    """
    device = validate_device_id(device_id)
    device_root = Path(config_dir) / ARCHIVE_DIRECTORY / device
    try:
        info = device_root.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISDIR(info.st_mode):
        raise ReportValidationError("Archive path contains a symlink or non-directory")
    done = 0
    with os.scandir(device_root) as entries:
        legacy = [e for e in entries if e.name.endswith(".json")
                  and _ARCHIVE_FILE.fullmatch(e.name)
                  and e.is_file(follow_symlinks=False)]
    for entry in legacy:
        digest = _ARCHIVE_FILE.fullmatch(entry.name).group(1)
        source = Path(entry.path)
        try:
            if not _verify_existing(source, digest):
                continue
            st = source.lstat()
            raw = source.read_bytes() if not source.is_symlink() else b""
            target = device_root / f"report_{digest}.json.gz"
            _write_private_gz(device_root, target, raw, digest, st.st_mtime)
            if _verify_existing(target, digest):
                os.unlink(source)
                done += 1
        except (ReportValidationError, OSError):
            continue
    return done


def purge_reports(config_dir: str, device_id: str, older_than_days: int) -> int:
    """Delete archived captures older than N days; the newest always stays.

    Same rules as the automatic retention (file time = the period's end for
    imported history; symlinks and foreign files are never touched).
    """
    device = validate_device_id(device_id)
    if older_than_days <= 0:
        raise ReportValidationError("older_than_days must be at least 1")
    device_root = Path(config_dir) / ARCHIVE_DIRECTORY / device
    try:
        info = device_root.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISDIR(info.st_mode):
        raise ReportValidationError("Archive path contains a symlink or non-directory")
    newest: tuple[float, Path] | None = None
    with os.scandir(device_root) as entries:
        for entry in entries:
            if _ARCHIVE_FILE.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                mtime = entry.stat(follow_symlinks=False).st_mtime
                if newest is None or mtime > newest[0]:
                    newest = (mtime, Path(entry.path))
    if newest is None:
        return 0
    return prune_reports(device_root, newest[1], older_than_days, time.time())


def select_history_periods(
    index: Any, latest_id: Any, archived_ids: set[str], now: float, days: int
) -> list[dict[str, Any]]:
    """Past periods to fetch: ended in the last `days` days, not yet archived.

    `index` is the latest report's navigation_data (entries with "id" and
    "to", an epoch-seconds end time). Newest first, so an interrupted import
    has already filled the most useful (recent) history.
    """
    if not isinstance(index, list) or days <= 0:
        return []
    cutoff = now - days * 86400
    picked = []
    for entry in index:
        if not isinstance(entry, dict):
            continue
        pid, end = entry.get("id"), entry.get("to")
        if not _safe_identity(pid) or pid is None or not _is_number(end):
            continue
        if end < cutoff or pid == latest_id or str(pid) in archived_ids:
            continue
        picked.append({"id": pid, "to": end})
    picked.sort(key=lambda e: e["to"], reverse=True)
    return picked


def archived_period_ids(config_dir: str, device_id: str) -> set[str]:
    """Period ids already in the archive (any version of each period)."""
    device = validate_device_id(device_id)
    device_root = Path(config_dir) / ARCHIVE_DIRECTORY / device
    ids: set[str] = set()
    try:
        entries = list(os.scandir(device_root))
    except FileNotFoundError:
        return ids
    for entry in entries:
        if not _ARCHIVE_FILE.fullmatch(entry.name) or not entry.is_file(follow_symlinks=False):
            continue
        try:
            envelope = read_envelope(Path(entry.path))
        except (ValueError, OSError, EOFError, UnicodeError):
            continue
        source = envelope.get("source") if isinstance(envelope, dict) else None
        pid = source.get("period_id") if isinstance(source, dict) else None
        if pid is None and isinstance(envelope, dict) and isinstance(envelope.get("response"), dict):
            pid = envelope["response"].get("id")
        if pid is not None:
            ids.add(str(pid))
    return ids


def archived_period_values(config_dir: str, device_id: str) -> list[tuple[float, dict[str, Any]]]:
    """(period end epoch-s, numeric fields) for every archived period.

    One entry per period id: the newest capture of that period wins. Only
    the allowlisted numeric fields are returned, as Emfit sent them, minus
    the not-yet-calculated zeros (report_value).
    """
    device = validate_device_id(device_id)
    device_root = Path(config_dir) / ARCHIVE_DIRECTORY / device
    best: dict[str, tuple[float, float, dict[str, Any]]] = {}
    try:
        entries = list(os.scandir(device_root))
    except FileNotFoundError:
        return []
    for entry in entries:
        if not _ARCHIVE_FILE.fullmatch(entry.name) or not entry.is_file(follow_symlinks=False):
            continue
        try:
            envelope = read_envelope(Path(entry.path))
            mtime = entry.stat(follow_symlinks=False).st_mtime
        except (ValueError, OSError, EOFError, UnicodeError):
            continue
        payload = envelope.get("response") if isinstance(envelope, dict) else None
        if not isinstance(payload, dict):
            continue
        end = payload.get("time_end")
        pid = payload.get("id")
        if not _is_number(end) or pid is None:
            continue
        values = {
            k: v for k in _NUMERIC_FIELDS
            if (v := report_value(k, payload.get(k))) is not None
        }
        key = str(pid)
        if key not in best or mtime > best[key][1]:
            best[key] = (float(end), mtime, values)
    return sorted((end, values) for end, _m, values in best.values())


def validate_period_id(value: Any) -> str:
    """Return a path-safe period identifier (it goes into a request URL)."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ReportValidationError("Period ID must be a string or integer")
    result = str(value)
    if not _PERIOD_ID.fullmatch(result):
        raise ReportValidationError("Period ID contains unsupported characters")
    return result


class PeriodIndex:
    """Which periods exist, and which of them are in the archive.

    Two sources, merged by period id:
    - the archive: every capture's period id, start, end and sleep score
      (the newest capture of a period wins);
    - Emfit's own index of all periods (`navigation_data`), taken from the
      most recently fetched capture that has one. Periods listed there but
      not archived are the ones that can still be downloaded.

    Reading a capture means decompressing it, so each file is read once and
    remembered by name; `refresh` only reads files it has not seen. All
    methods are synchronous and belong in the HA executor.
    """

    def __init__(self, config_dir: str, device_id: str) -> None:
        self._device = validate_device_id(device_id)
        self._root = Path(config_dir) / ARCHIVE_DIRECTORY / self._device
        self._files: dict[str, dict[str, Any] | None] = {}

    def refresh(self) -> None:
        seen: set[str] = set()
        try:
            info = self._root.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise FileNotFoundError
            entries = list(os.scandir(self._root))
        except FileNotFoundError:
            self._files = {}
            return
        for entry in entries:
            if not _ARCHIVE_FILE.fullmatch(entry.name) or not entry.is_file(follow_symlinks=False):
                continue
            seen.add(entry.name)
            if entry.name not in self._files:
                self._files[entry.name] = self._read_meta(Path(entry.path))
        for name in set(self._files) - seen:
            del self._files[name]

    def _read_meta(self, path: Path) -> dict[str, Any] | None:
        try:
            envelope = read_envelope(path)
            mtime = path.lstat().st_mtime
        except (ValueError, OSError, EOFError, UnicodeError):
            return None
        if not isinstance(envelope, dict):
            return None
        payload, source = envelope.get("response"), envelope.get("source")
        if not isinstance(payload, dict) or not isinstance(source, dict):
            return None
        if source.get("device_id") != self._device:
            return None
        pid, start, end = payload.get("id"), payload.get("time_start"), payload.get("time_end")
        if pid is None or not _safe_identity(pid) or not _is_number(start) or not _is_number(end):
            return None
        fetched = source.get("fetched_at_utc")
        navigation = []
        nav = payload.get("navigation_data")
        if isinstance(nav, list):
            for item in nav:
                if not isinstance(item, dict):
                    continue
                nid, nfrom, nto = item.get("id"), item.get("from"), item.get("to")
                if (nid is not None and _safe_identity(nid)
                        and _is_number(nfrom) and _is_number(nto)):
                    navigation.append((str(nid), float(nfrom), float(nto)))
        score = payload.get("sleep_score")
        return {
            "id": str(pid), "from": float(start), "to": float(end),
            "score": score if _is_number(score) else None,
            "fetched": fetched if isinstance(fetched, str) else "",
            "mtime": mtime, "path": path, "navigation": navigation,
        }

    def _best(self) -> dict[str, dict[str, Any]]:
        """Newest capture per period id (by fetch time, then file time)."""
        best: dict[str, dict[str, Any]] = {}
        for meta in self._files.values():
            if meta is None:
                continue
            cur = best.get(meta["id"])
            if cur is None or (meta["fetched"], meta["mtime"]) > (cur["fetched"], cur["mtime"]):
                best[meta["id"]] = meta
        return best

    def periods(self) -> list[dict[str, Any]]:
        """Every known period, oldest first.

        {"id", "from", "to" (epoch seconds), "archived", "score"}; score is
        None for a period that is not archived or has no sleep analysis.
        """
        best = self._best()
        # While a period is still growing, Emfit gives it a NEW id each time
        # it is extended (seen 2026-12-05: three ids for one night, same
        # start, later ends). Earlier captures then describe a period that no
        # longer exists. Among archived periods with the same start, keep the
        # most recently fetched one.
        by_start: dict[float, dict[str, Any]] = {}
        for meta in best.values():
            cur = by_start.get(meta["from"])
            if cur is None or (meta["fetched"], meta["mtime"]) > (cur["fetched"], cur["mtime"]):
                by_start[meta["from"]] = meta
        best = {meta["id"]: meta for meta in by_start.values()}
        out: dict[str, dict[str, Any]] = {}
        with_nav = [m for m in self._files.values() if m and m["navigation"]]
        if with_nav:
            newest = max(with_nav, key=lambda m: (m["fetched"], m["mtime"]))
            for pid, start, end in newest["navigation"]:
                out[pid] = {"id": pid, "from": start, "to": end, "archived": False, "score": None}
        superseded = set(self._best()) - set(best)
        for pid in superseded:
            out.pop(pid, None)
        for pid, meta in best.items():
            out[pid] = {"id": pid, "from": meta["from"], "to": meta["to"],
                        "archived": True, "score": meta["score"]}
        return sorted(out.values(), key=lambda p: (p["to"], p["from"]))

    def read(self, period_id: str) -> dict[str, Any] | None:
        """The newest archived capture of one period, as prepare_report's
        summary, or None when it is not archived or does not verify."""
        meta = self._best().get(str(period_id))
        if meta is None:
            return None
        path = meta["path"]
        digest = _ARCHIVE_FILE.fullmatch(path.name).group(1)
        try:
            envelope = read_envelope(path)
            payload = envelope["response"]
            if hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest() != digest:
                return None
            return prepare_report(payload, self._device, envelope["source"]["fetched_at_utc"])
        except (ValueError, OSError, EOFError, UnicodeError, KeyError, TypeError):
            return None

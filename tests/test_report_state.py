"""Archive restoration and HA event/cache tests, with synthetic-only fixtures.

Keep the report-state module importable without installing the full HA core
in the lightweight GitHub Actions job.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "emfit_qs"
PKG = "_emfit_report_state_test_package"


def _load_report_modules():
    package = types.ModuleType(PKG)
    package.__path__ = [str(ROOT)]
    const = types.ModuleType(f"{PKG}.const")
    const.DOMAIN = "emfit_qs"
    ha = types.ModuleType("homeassistant")
    ha.__path__ = []
    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = object

    with patch.dict(sys.modules, {
        PKG: package,
        f"{PKG}.const": const,
        "homeassistant": ha,
        "homeassistant.core": ha_core,
    }):
        sleep_spec = importlib.util.spec_from_file_location(
            f"{PKG}.sleep_report", ROOT / "sleep_report.py"
        )
        sleep = importlib.util.module_from_spec(sleep_spec)
        sys.modules[sleep_spec.name] = sleep
        sleep_spec.loader.exec_module(sleep)

        state_spec = importlib.util.spec_from_file_location(
            f"{PKG}.report_state", ROOT / "report_state.py"
        )
        state = importlib.util.module_from_spec(state_spec)
        sys.modules[state_spec.name] = state
        state_spec.loader.exec_module(state)

    return sleep, state


sleep, state = _load_report_modules()
DEVICE = "synthetic_device"
FETCH_TIME = "2026-02-02T09:00:00+00:00"


def sample_payload(score=78):
    return {
        "id": "period_synthetic",
        "device_id": DEVICE,
        "from_utc": "2026-02-01 23:00:00",
        "to_utc": "2026-02-02 07:00:00",
        "sleep_score": score,
        "sleep_class_deep_duration": 4380,
        "hrv_rmssd_morning": 34.1,
    }


class DummyBus:
    def __init__(self):
        self.events = []

    def async_fire(self, event_type, payload):
        self.events.append((event_type, payload))


class DummyHass:
    def __init__(self):
        self.data = {}
        self.bus = DummyBus()


class ReportStateTests(unittest.TestCase):
    def test_roundtrip_restore_after_restart(self):
        with tempfile.TemporaryDirectory() as root:
            saved = sleep.write_report(root, sample_payload(), DEVICE, FETCH_TIME)
            result = state.load_latest_report(root, DEVICE)
            self.assertEqual(result["scalars"]["sleep_score"], 78)
            self.assertEqual(result["period_id"], "period_synthetic")
            self.assertEqual(result["fetched_at_utc"], FETCH_TIME)
            self.assertEqual(Path(saved["saved_file"]).parent.name, DEVICE)

    def test_latest_changed_snapshot_wins(self):
        with tempfile.TemporaryDirectory() as root:
            prior = sleep.write_report(root, sample_payload(70), DEVICE, FETCH_TIME)
            newest = sleep.write_report(root, sample_payload(88), DEVICE, FETCH_TIME)
            os.utime(prior["saved_file"], ns=(1000, 1000))
            os.utime(newest["saved_file"], ns=(2000, 2000))
            result = state.load_latest_report(root, DEVICE)
            self.assertEqual(result["scalars"]["sleep_score"], 88)

    def test_corrupted_capture_is_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            good = sleep.write_report(root, sample_payload(), DEVICE, FETCH_TIME)
            broken = Path(good["saved_file"]).parent / ("report_" + "f" * 64 + ".json")
            broken.write_text("{", encoding="utf-8")
            old = Path(good["saved_file"])
            os.utime(old, ns=(1000, 1000))
            os.utime(broken, ns=(2000, 2000))
            restored = state.load_latest_report(root, DEVICE)
            self.assertEqual(restored["scalars"]["sleep_score"], 78)

    def test_unrelated_archive_does_not_restore(self):
        with tempfile.TemporaryDirectory() as root:
            sleep.write_report(root, sample_payload(), DEVICE, FETCH_TIME)
            self.assertIsNone(state.load_latest_report(root, "another_device"))

    def test_symlink_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            Path(root, sleep.ARCHIVE_DIRECTORY).symlink_to(
                outside, target_is_directory=True
            )
            self.assertIsNone(state.load_latest_report(root, DEVICE))

    def test_publish_and_clear_follow_entry_lifecycle(self):
        hass = DummyHass()
        summary = sleep.prepare_report(sample_payload(), DEVICE, FETCH_TIME)
        state.publish_report(hass, "entry_A", summary)
        self.assertEqual(
            state.get_report(hass, "entry_A")["scalars"]["sleep_score"], 78
        )
        self.assertEqual(
            hass.bus.events,
            [(state.EVENT_REPORT_UPDATED, {"entry_id": "entry_A"})],
        )
        state.clear_report(hass, "entry_A")
        self.assertIsNone(state.get_report(hass, "entry_A"))
        self.assertEqual(len(hass.bus.events), 1)


if __name__ == "__main__":
    unittest.main()

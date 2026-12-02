"""Tests for the optional cloud sleep-report capture (no HA installation needed)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


MODULE = (
    Path(__file__).resolve().parents[1]
    / "custom_components" / "emfit_qs" / "sleep_report.py"
)
spec = importlib.util.spec_from_file_location("emfit_sleep_report_under_test", MODULE)
report = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(report)

DEVICE = "example_cloud_device"
FETCHED_AT = "2026-01-03T08:00:00+00:00"


def sample_payload() -> dict:
    return {
        "id": "example_period",
        "device_id": DEVICE,
        "from_utc": "2026-01-02 22:30:00",
        "to_utc": "2026-01-03 06:30:00",
        "sleep_score": 73,
        "sleep_score_2": 86,
        "sleep_class_deep_duration": 4900,
        "sleep_class_rem_percent": 23,
        "hrv_rmssd_morning": 34.2,
        "measured_hr_avg": 56,
        "sleep_epoch_datapoints": [[100, 1], [130, 3]],
    }


class SleepReportTests(unittest.TestCase):
    def test_cloud_scores_and_stages_not_rescored(self):
        result = report.prepare_report(sample_payload(), DEVICE, FETCHED_AT)
        self.assertEqual(result["scalars"]["sleep_score"], 73)
        self.assertEqual(result["scalars"]["sleep_score_2"], 86)
        self.assertEqual(result["scalars"]["sleep_class_deep_duration"], 4900)
        self.assertEqual(result["scalars"]["sleep_class_rem_percent"], 23)
        self.assertEqual(result["scalars"]["hrv_rmssd_morning"], 34.2)

    def test_series_is_bounded_metadata_not_exposed_values(self):
        result = report.prepare_report(sample_payload(), DEVICE, FETCHED_AT)
        self.assertEqual(result["series"]["sleep_epoch_datapoints"],
                         {"type": "list", "count": 2})
        self.assertNotIn("response", result)

    def test_wrong_device_is_rejected(self):
        with self.assertRaises(report.ReportValidationError):
            report.prepare_report(sample_payload(), "another_device", FETCHED_AT)

    def test_invalid_finite_numbers_are_not_published(self):
        p = sample_payload()
        p["hrv_rmssd_morning"] = float("nan")
        result = report.prepare_report(p, DEVICE, FETCHED_AT)
        self.assertIsNone(result["scalars"]["hrv_rmssd_morning"])
        self.assertIn("hrv_rmssd_morning", result["invalid_fields"])
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(report.ReportValidationError):
                report.write_report(root, p, DEVICE, FETCHED_AT)

    def test_null_values_stay_null(self):
        p = sample_payload()
        p["sleep_score"] = None
        result = report.prepare_report(p, DEVICE, FETCHED_AT)
        self.assertIsNone(result["scalars"]["sleep_score"])

    def test_api_error_is_rejected(self):
        p = sample_payload()
        p["error"] = "upstream_error"
        with self.assertRaises(report.ReportValidationError):
            report.prepare_report(p, DEVICE, FETCHED_AT)

    def test_reject_unsafe_device_identifier(self):
        with self.assertRaises(report.ReportValidationError):
            report.validate_device_id("../etc")
        with self.assertRaises(report.ReportValidationError):
            report.validate_device_id(True)

    def test_exactly_41_unique_cloud_metrics_are_exposed(self):
        """Prevent a missing or invented field in the report sensor mapping."""
        sensor_source = (
            MODULE.parent / "sensor.py"
        ).read_text(encoding="utf-8")
        syntax_tree = ast.parse(sensor_source)
        definitions = [
            node for node in syntax_tree.body
            if isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "_REPORT_METRICS"
        ]
        self.assertEqual(len(definitions), 1)
        metrics = ast.literal_eval(definitions[0].value)
        keys = [item[0] for item in metrics]
        self.assertEqual(len(keys), 41)
        self.assertEqual(len(set(keys)), 41)
        self.assertEqual(set(keys), set(report._NUMERIC_FIELDS))
        for key, name, icon, unit, divisor, decimals in metrics:
            self.assertTrue(name and isinstance(name, str))
            self.assertTrue(icon.startswith("mdi:"))
            self.assertGreater(divisor, 0)
            self.assertGreaterEqual(decimals, 0)
            if key.endswith("_duration") and key != "sleep_onset_duration":
                self.assertIn(divisor, (60, 3600))
            if key.endswith("_percent") or key.startswith("sleep_score"):
                self.assertEqual(divisor, 1)

    def test_archives_are_integration_scoped_and_symlinks_blocked(self):
        with tempfile.TemporaryDirectory() as root:
            saved = report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)
            location = Path(saved["saved_file"])
            self.assertEqual(
                location.parent.parent, Path(root) / report.ARCHIVE_DIRECTORY
            )
            self.assertEqual(location.parent.stat().st_mode & 0o777, 0o700)

        with tempfile.TemporaryDirectory() as root:
            with tempfile.TemporaryDirectory() as outside:
                (Path(root) / report.ARCHIVE_DIRECTORY).symlink_to(
                    outside, target_is_directory=True
                )
                with self.assertRaises(report.ReportValidationError):
                    report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)

    def test_reject_oversized_reports_before_writing(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.object(report, "MAX_REPORT_BYTES", 100):
                with self.assertRaises(report.ReportValidationError):
                    report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)
            self.assertFalse((Path(root) / report.ARCHIVE_DIRECTORY).exists())

    def test_archive_is_private_immutable_and_deduplicated(self):
        p = sample_payload()
        with tempfile.TemporaryDirectory() as root:
            first = report.write_report(root, p, DEVICE, FETCHED_AT)
            self.assertEqual(first["result"], "saved")
            location = Path(first["saved_file"])
            self.assertTrue(location.is_file())
            self.assertEqual(location.stat().st_mode & 0o777, 0o600)
            with location.open(encoding="utf-8") as file:
                envelope = json.load(file)
            self.assertEqual(envelope["response"]["sleep_score"], 73)
            second = report.write_report(root, p, DEVICE, FETCHED_AT)
            self.assertEqual(second["result"], "already_saved")
            self.assertEqual(first["saved_file"], second["saved_file"])
            newer = dict(p, sleep_score=74)
            changed = report.write_report(root, newer, DEVICE, FETCHED_AT)
            self.assertEqual(changed["result"], "saved")
            self.assertNotEqual(first["saved_file"], changed["saved_file"])

    def test_default_retention_keeps_every_capture(self):
        with tempfile.TemporaryDirectory() as root:
            old = Path(report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)["saved_file"])
            os.utime(old, (0, 0))  # 1970: older than any cutoff
            new = report.write_report(root, dict(sample_payload(), sleep_score=74), DEVICE, FETCHED_AT)
            self.assertEqual(new["pruned_reports"], 0)
            self.assertTrue(old.is_file())

    def test_retention_prunes_only_old_regular_archive_files(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            old = Path(report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)["saved_file"])
            folder = old.parent
            os.utime(old, (0, 0))
            recent = Path(report.write_report(
                root, dict(sample_payload(), sleep_score=72), DEVICE, FETCHED_AT)["saved_file"])
            # A link named like an archive, pointing at an old file outside the archive.
            victim = Path(outside) / "victim.json"
            victim.write_text("{}", encoding="utf-8")
            os.utime(victim, (0, 0))
            link = folder / ("report_" + "a" * 64 + ".json")
            os.symlink(victim, link)
            # An old file whose name is not an archive name.
            foreign = folder / "notes.json"
            foreign.write_text("{}", encoding="utf-8")
            os.utime(foreign, (0, 0))

            newest = report.write_report(
                root, dict(sample_payload(), sleep_score=74), DEVICE, FETCHED_AT, 30)
            self.assertEqual(newest["pruned_reports"], 1)
            self.assertFalse(old.exists())
            self.assertTrue(recent.is_file())
            self.assertTrue(Path(newest["saved_file"]).is_file())
            self.assertTrue(link.is_symlink())
            self.assertTrue(victim.is_file())
            self.assertTrue(foreign.is_file())

    def test_retention_never_removes_the_capture_just_confirmed(self):
        with tempfile.TemporaryDirectory() as root:
            saved = Path(report.write_report(root, sample_payload(), DEVICE, FETCHED_AT)["saved_file"])
            os.utime(saved, (0, 0))
            again = report.write_report(root, sample_payload(), DEVICE, FETCHED_AT, 1)
            self.assertEqual(again["result"], "already_saved")
            self.assertEqual(again["pruned_reports"], 0)
            self.assertTrue(saved.is_file())


if __name__ == "__main__":
    unittest.main()

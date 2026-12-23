"""The translation record: complete, and the page generated from it up to date."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "custom_components" / "emfit_qs"


def _load_tool():
    path = REPO / "dev" / "translation_provenance.py"
    spec = importlib.util.spec_from_file_location("_translation_provenance_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TranslationStatusTest(unittest.TestCase):
    def setUp(self):
        self.tool = _load_tool()
        self.record = self.tool.load_record()

    def test_page_matches_record(self):
        self.assertEqual(
            self.tool.PAGE.read_text(encoding="utf-8"),
            self.tool.render(self.record),
            "run: python dev/translation_provenance.py render",
        )

    def test_every_shipped_language_is_recorded(self):
        codes = {p.stem for d in ("translations", "frontend/translations") for p in (BASE / d).glob("*.json")}
        self.assertEqual(codes - {"en"} - set(self.record["languages"]), set())

    def test_history_starts_with_a_draft(self):
        for code, language in self.record["languages"].items():
            with self.subTest(code):
                self.assertEqual(language["events"][0]["stage"], "draft")


if __name__ == "__main__":
    unittest.main()

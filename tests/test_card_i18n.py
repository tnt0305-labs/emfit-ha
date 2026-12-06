"""The card's language files: frontend/translations/*.json.

Checks that the English built into the card is the same text as en.json, that
every other language only uses keys and {placeholders} English has, that the
card asks for no key English lacks, and that the server side reads the files
safely.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "emfit_qs"
CARD = ROOT / "frontend" / "emfit-vitals-card.js"
TRANSLATIONS = ROOT / "frontend" / "translations"

_PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def _load_card_i18n():
    spec = importlib.util.spec_from_file_location("_emfit_card_i18n_test", ROOT / "card_i18n.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _builtin_english() -> dict[str, str]:
    text = CARD.read_text(encoding="utf-8")
    start = text.index("const EMFIT_I18N_EN = ") + len("const EMFIT_I18N_EN = ")
    end = text.index(";\n/* i18n-en-end */", start)
    return json.loads(text[start:end])


def _file(code: str) -> dict[str, str]:
    return json.loads((TRANSLATIONS / f"{code}.json").read_text(encoding="utf-8"))


class CardTranslationFiles(unittest.TestCase):
    def test_builtin_english_matches_en_json(self):
        builtin, on_disk = _builtin_english(), _file("en")
        self.assertEqual(list(builtin.items()), list(on_disk.items()),
                         "the EMFIT_I18N_EN block in the card and frontend/translations/en.json differ")

    def test_other_languages_fit_english(self):
        english = _file("en")
        for path in sorted(TRANSLATIONS.glob("*.json")):
            if path.stem == "en":
                continue
            with self.subTest(language=path.stem):
                strings = json.loads(path.read_text(encoding="utf-8"))
                self.assertIsInstance(strings, dict)
                self.assertEqual(sorted(set(strings) - set(english)), [], "keys English does not have")
                for key, value in strings.items():
                    self.assertIsInstance(value, str, key)
                    self.assertTrue(value.strip(), f"{key} is empty: leave the key out instead")
                    self.assertEqual(sorted(_PLACEHOLDER.findall(value)),
                                     sorted(_PLACEHOLDER.findall(english[key])),
                                     f"{key}: the {{placeholders}} must match English")

    def test_card_only_asks_for_keys_english_has(self):
        english = _builtin_english()
        text = CARD.read_text(encoding="utf-8")
        asked = set(re.findall(r"\b_?t\('([a-z0-9_.]+)'", text))
        asked |= set(re.findall(r"emfitT\([^,()]+(?:\([^()]*\))?, '([a-z0-9_.]+)'", text))
        # Dashboard keys also sit in tables (label keys looked up later), so
        # take every quoted 'dash.…' literal too.
        asked |= set(re.findall(r"'(dash\.[a-z0-9_.]+)'", text))
        self.assertGreater(len(asked), 40)
        self.assertEqual(sorted(asked - set(english)), [])


class CardStringsLookup(unittest.TestCase):
    def setUp(self):
        self.module = _load_card_i18n()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "translations"
        self.dir.mkdir()
        self.module.TRANSLATIONS_DIR = self.dir
        (self.dir / "en.json").write_text('{"a": "A", "b": "B"}', encoding="utf-8")
        (self.dir / "pt.json").write_text('{"a": "pt A", "b": "pt B"}', encoding="utf-8")
        (self.dir / "pt-BR.json").write_text('{"b": "br B", "c": 3, "d": ""}', encoding="utf-8")
        (self.dir / "xx.json").write_text("not json", encoding="utf-8")
        (Path(self.tmp.name) / "secret.json").write_text('{"a": "leak"}', encoding="utf-8")

    def test_english_is_never_sent(self):
        self.assertEqual(self.module.card_strings("en"), {})
        self.assertEqual(self.module.card_strings("en-GB"), {})

    def test_base_language_then_exact(self):
        self.assertEqual(self.module.card_strings("pt"), {"a": "pt A", "b": "pt B"})
        self.assertEqual(self.module.card_strings("pt-BR"), {"a": "pt A", "b": "br B"})

    def test_missing_or_broken_file_is_empty(self):
        self.assertEqual(self.module.card_strings("sv"), {})
        self.assertEqual(self.module.card_strings("xx"), {})

    def test_only_language_codes_reach_the_disk(self):
        for bad in ("../secret", "..", "", "pt/../../secret", "pt.json", "a" * 40):
            with self.subTest(language=bad):
                self.assertEqual(self.module.card_strings(bad), {})


if __name__ == "__main__":
    unittest.main()

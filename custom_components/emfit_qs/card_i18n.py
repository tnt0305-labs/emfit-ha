"""Text for the bundled card and Sleep dashboard, one file per language.

Home Assistant's translations/*.json cannot carry a card's text, so the card's
languages live in frontend/translations/<code>.json and the card asks for the
user's language over the websocket. English is built into the card itself;
frontend/translations/en.json is the copy translators start from.

No Home Assistant imports: the unit tests load this module on its own.
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re

TRANSLATIONS_DIR = Path(__file__).parent / "frontend" / "translations"

# Language codes as Home Assistant spells them: fi, sv, pt-BR, zh-Hans, sr-Latn.
# The code becomes a file name, so nothing else gets through.
_LANGUAGE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}")


def _read(code: str) -> dict[str, str]:
    path = TRANSLATIONS_DIR / f"{code}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str) and v}


@lru_cache(maxsize=32)
def card_strings(language: str) -> dict[str, str]:
    """The card's text in `language`: its base language's file (pt for pt-BR)
    with the exact one on top. Empty for English, which the card has built in,
    and for a language with no file. Reads files: call it in the executor."""
    if not _LANGUAGE.fullmatch(language or ""):
        return {}
    base = language.split("-")[0]
    strings: dict[str, str] = {}
    for code in dict.fromkeys((base, language)):
        if code != "en":
            strings.update(_read(code))
    return strings

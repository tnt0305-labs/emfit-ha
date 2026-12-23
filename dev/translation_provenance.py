"""Keep the record of who or what wrote and checked each translation.

Record: docs/translation-provenance.json (one list of events per language)
Page:   docs/translation-status.md (generated from the record; do not edit)

  python dev/translation_provenance.py render
  python dev/translation_provenance.py draft  de --name German --by "..." --date 2026-12-23
  python dev/translation_provenance.py review de --stage native-review --by "..." \\
         --date 2027-01-10 --before main [--after DIR] [--note "..."]

--stage is ai-review, native-review or correction. --before is a Git revision,
or a folder with translations/<code>.json and frontend/<code>.json; --after
defaults to the files in this repository. The list of changes comes from
comparing the two, never from typing it in.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
RECORD = REPO / "docs" / "translation-provenance.json"
PAGE = REPO / "docs" / "translation-status.md"
BASE = "custom_components/emfit_qs"
PARTS = {
    "integration": (f"{BASE}/translations/{{}}.json", "translations/{}.json"),
    "card": (f"{BASE}/frontend/translations/{{}}.json", "frontend/{}.json"),
}
LEVELS = {
    "draft": (1, "AI draft"),
    "ai-review": (2, "AI-reviewed"),
    "native-review": (3, "Native-reviewed"),
}

INTRO = """# Translation status

How each language was made, and who has checked it. This page is generated from
[translation-provenance.json](translation-provenance.json) by
`dev/translation_provenance.py`; do not edit it by hand.

| Level | Meaning |
| --- | --- |
| 1. AI draft | Written by an AI model. Only automatic checks have run, such as every text present and placeholders intact. |
| 2. AI-reviewed | A different AI model has translated it independently and compared the two. |
| 3. Native-reviewed | A native speaker has read it. |

What each review changed is listed under [History](#history). A correction fixes
specific texts and does not raise the level.

## Native speakers: corrections welcome

Do you speak one of these languages? Your corrections are very welcome, from a
single awkward word to a full read-through. Either way works:

- **[Open an issue](https://github.com/tnt0305-labs/emfit-ha/issues/new?template=translation.yml)**
  with the text you see and the wording you would use. You do not need to know
  Git or find the right file.
- **Open a pull request** that edits the language's two files;
  [translating.md](translating.md) explains them.

Languages marked "not yet" below exist as drafts but are not in the integration.
To read one before it is added, open an issue and ask for the draft.

Please say whether you are a native speaker, and whether you would like to be
named in the record.

## Languages

| Language | Code | In the integration | Level | Last change | By |
| --- | --- | --- | --- | --- | --- |
"""


def load_record() -> dict:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def shipped(code: str) -> bool:
    return any((REPO / repo_path.format(code)).exists() for repo_path, _ in PARTS.values())


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(_flat(value, name))
        else:
            out[name] = value
    return out


def _read(source: str | None, part: str, code: str) -> dict[str, str]:
    repo_path, folder_path = (p.format(code) for p in PARTS[part])
    if source is None:
        text = (REPO / repo_path).read_text(encoding="utf-8")
    elif Path(source).is_dir():
        text = (Path(source) / folder_path).read_text(encoding="utf-8")
    else:
        text = subprocess.run(
            ["git", "show", f"{source}:{repo_path}"],
            cwd=REPO, check=True, capture_output=True, encoding="utf-8",
        ).stdout
    return _flat(json.loads(text))


def changes(before: str, after: str | None, code: str) -> list[dict[str, str]]:
    out = []
    for part in PARTS:
        old, new = _read(before, part, code), _read(after, part, code)
        for key in dict.fromkeys([*old, *new]):
            if old.get(key) != new.get(key):
                out.append({"key": f"{part}:{key}", "before": old.get(key, ""), "after": new.get(key, "")})
    return out


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", "<br>")


def render(record: dict) -> str:
    languages = record["languages"]
    order = sorted(languages, key=lambda c: (not shipped(c), languages[c]["name"]))
    lines = []
    for code in order:
        events = languages[code]["events"]
        number, label = max(LEVELS[e["stage"]] for e in events if e["stage"] in LEVELS)
        last = events[-1]
        lines.append(
            f"| {languages[code]['name']} | `{code}` | {'yes' if shipped(code) else 'not yet'} "
            f"| {number}. {label} | {last['date']} | {last['by']} |"
        )
    lines += ["", "## History"]
    for code in order:
        events = languages[code]["events"]
        lines += ["", f"### {languages[code]['name']} (`{code}`)", ""]
        for e in events:
            text = f"- {e['date']}, {e['stage']}: {e['by']}."
            if "changes" in e:
                count = len(e["changes"])
                text += f" {count} text{'' if count == 1 else 's'} changed."
            lines.append(f"{text} {e['note']}" if e.get("note") else text)
        for e in events:
            if e.get("changes"):
                lines += ["", f"Changes, {e['date']} ({e['stage']}):", "", "| Key | Before | After |", "| --- | --- | --- |"]
                lines += [f"| `{c['key']}` | {_cell(c['before'])} | {_cell(c['after'])} |" for c in e["changes"]]
    return INTRO + "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["render", "draft", "review"])
    parser.add_argument("code", nargs="?")
    parser.add_argument("--stage", choices=["ai-review", "native-review", "correction"])
    for option in ("--name", "--by", "--date", "--note", "--before", "--after"):
        parser.add_argument(option)
    args = parser.parse_args()
    record = load_record()
    if args.command != "render":
        if not (args.code and args.by and args.date):
            parser.error("a language code, --by and --date are needed")
        event = {"date": args.date, "stage": args.stage or "draft", "by": args.by}
        if args.note:
            event["note"] = args.note
        if args.command == "draft":
            if args.stage or not args.name or args.code in record["languages"]:
                parser.error("draft needs --name, no --stage, and a language not yet in the record")
            record["languages"][args.code] = {"name": args.name, "events": [event]}
        else:
            if not (args.stage and args.before) or args.code not in record["languages"]:
                parser.error("review needs --stage, --before, and a language already in the record")
            event["changes"] = changes(args.before, args.after, args.code)
            record["languages"][args.code]["events"].append(event)
        RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    PAGE.write_text(render(record), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())

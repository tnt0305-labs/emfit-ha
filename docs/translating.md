# Translating

Corrections from native speakers are very welcome, by pull request or as an
[issue](https://github.com/tnt0305-labs/emfit-ha/issues/new?template=translation.yml).
[translation-status.md](translation-status.md) shows who or what wrote each
language, who has checked it, and what each check changed.

Text lives in two places, because Home Assistant only translates part of it
for a custom integration. Both follow the language chosen in the user's Home
Assistant profile, and both fall back to English for anything left out.

| What | Files | Covers |
| --- | --- | --- |
| The integration | `custom_components/emfit_qs/translations/<code>.json` | setup and options dialogs, entity names and states, actions |
| The card and the Sleep dashboard | `custom_components/emfit_qs/frontend/translations/<code>.json` | chips, tooltips and status line of the vitals card, the card's editor, every heading and tile name of the Sleep dashboard |

`<code>` is the language code Home Assistant uses: `fi`, `sv`, `de`,
`pt-BR`, `zh-Hans`.

## Adding a language

1. Copy `translations/en.json` to `translations/<code>.json` and translate
   the values. This is Home Assistant's standard format.
2. Copy `frontend/translations/en.json` to
   `frontend/translations/<code>.json` and translate the values.
3. Restart Home Assistant and reload the browser page.

In both files, translate only the text to the right of each colon. Leave the
keys, and anything in `{curly braces}`, exactly as they are: `{time}`,
`{series}` and the like are filled in when the text is shown.

A regional file only needs what differs: `pt-BR.json` is laid over `pt.json`,
which is laid over English. A key you leave out shows in English, so a partial
translation is fine; don't leave a key in with an empty value.

## The card's keys

| Keys | Where the text shows |
| --- | --- |
| `series.ha.*` | the six series on the legend chips and in the tooltip, with `theme: ha` (abbreviations) |
| `series.emfit.*` | the same six in Emfit's own wording, with `theme: emfit`. Keep them short: a long label widens the readout tile |
| `chip.*`, `view.*` | the chips beside the chart and their tooltips |
| `status.*` | the line under the chart while there is nothing to draw |
| `editor.*` | the card's dialog on a storage-mode dashboard |
| `dash.*` | the Sleep dashboard ([dashboard.md](dashboard.md)) |

Where Emfit's own app or qs.emfit.com has a word for something, use that word.

Not translated: the card's name in Home Assistant's card picker, and messages
in the browser console.

## For maintainers

Record every new language and every review with
`dev/translation_provenance.py` (its docstring shows how). It works out what
changed and rebuilds [translation-status.md](translation-status.md); a test
fails if a shipped language has no record or the page is out of date.

English is also built into the card (`EMFIT_I18N_EN` in
`frontend/emfit-vitals-card.js`), so it has its text before anything loads.
That block and `frontend/translations/en.json` must stay identical;
`tests/test_card_i18n.py` checks it, along with every other language's keys
and placeholders:

```
python -m unittest discover -s tests -p "test_*.py"
```

The card fetches other languages with the websocket command
`emfit_qs/card_strings` (`card_i18n.py`), once per page load.

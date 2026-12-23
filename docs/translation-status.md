# Translation status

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
| Finnish | `fi` | yes | 3. Native-reviewed | 2026-12-13 | Emfit and Tomas Blomberg |
| Brazilian Portuguese | `pt-BR` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Danish | `da` | not yet | 1. AI draft | 2026-12-18 | Claude Sonnet (Anthropic) |
| Dutch | `nl` | not yet | 1. AI draft | 2026-12-23 | Claude Opus 5.6 (Anthropic) |
| French | `fr` | not yet | 1. AI draft | 2026-12-18 | Claude Sonnet (Anthropic) |
| German | `de` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Italian | `it` | not yet | 1. AI draft | 2026-12-18 | Claude Sonnet (Anthropic) |
| Japanese | `ja` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Korean | `ko` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Norwegian Bokmål | `nb` | not yet | 1. AI draft | 2026-12-18 | Claude Sonnet (Anthropic) |
| Polish | `pl` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Portuguese | `pt` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Simplified Chinese | `zh-Hans` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |
| Spanish | `es` | not yet | 1. AI draft | 2026-12-23 | Claude Opus 5.6 (Anthropic) |
| Swedish | `sv` | not yet | 1. AI draft | 2026-12-18 | Claude Sonnet (Anthropic) |
| Traditional Chinese | `zh-Hant` | not yet | 1. AI draft | 2026-12-23 | Claude Sonnet 5.6 (Anthropic) |

## History

### Finnish (`fi`)

- 2026-12-03, draft: Claude (Anthropic).
- 2026-12-04, native-review: Tomas Blomberg. Integration, card and Sleep dashboard. Changes: see the Git history of the two fi.json files.
- 2026-12-13, native-review: Emfit and Tomas Blomberg. Terms, the dashboard notice and the setup texts added since. A few newer texts are not translated yet and show in English.

### Brazilian Portuguese (`pt-BR`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Danish (`da`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).

### Dutch (`nl`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).
- 2026-12-23, correction: Claude Opus 5.6 (Anthropic). 1 text changed. Menu names checked against Home Assistant 2026.12.2.

Changes, 2026-12-23 (correction):

| Key | Before | After |
| --- | --- | --- |
| `card:dash.no_integration` | Geen EMFIT QS-integratie gevonden. Voeg deze toe via **Instellingen → Apparaten & services** en laad deze pagina daarna opnieuw. | Geen EMFIT QS-integratie gevonden. Voeg deze toe via **Instellingen → Apparaten en diensten** en laad deze pagina daarna opnieuw. |

### French (`fr`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).

### German (`de`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Italian (`it`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).

### Japanese (`ja`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Korean (`ko`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Norwegian Bokmål (`nb`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).

### Polish (`pl`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Portuguese (`pt`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Simplified Chinese (`zh-Hans`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

### Spanish (`es`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).
- 2026-12-23, correction: Claude Opus 5.6 (Anthropic). 3 texts changed. Menu names checked against Home Assistant 2026.12.2.

Changes, 2026-12-23 (correction):

| Key | Before | After |
| --- | --- | --- |
| `integration:config.error.mat_cannot_reach_ha` | El dispositivo Emfit guardó los ajustes, pero no puede conectar con Home Assistant. Comprueba que la dirección local de Home Assistant (Ajustes → Sistema → Red) sea una a la que el dispositivo pueda acceder. | El dispositivo Emfit guardó los ajustes, pero no puede conectar con Home Assistant. Comprueba que la dirección local de Home Assistant (Configuración → Sistema → Red) sea una a la que el dispositivo pueda acceder. |
| `integration:config.error.no_internal_url` | Home Assistant no conoce su propia dirección local. Configúrala en Ajustes → Sistema → Red y vuelve a intentarlo. | Home Assistant no conoce su propia dirección local. Configúrala en Configuración → Sistema → Red y vuelve a intentarlo. |
| `card:dash.no_integration` | No se ha encontrado ninguna integración EMFIT QS. Añádela en **Ajustes → Dispositivos y servicios** y vuelve a cargar esta página. | No se ha encontrado ninguna integración EMFIT QS. Añádela en **Configuración → Dispositivos y servicios** y vuelve a cargar esta página. |

### Swedish (`sv`)

- 2026-12-18, draft: Claude Sonnet (Anthropic).

### Traditional Chinese (`zh-Hant`)

- 2026-12-23, draft: Claude Sonnet 5.6 (Anthropic).

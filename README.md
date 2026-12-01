# Emfit QS for Home Assistant (integration + vitals card)

**Status: unofficial community build (v0.2.0), shared privately with Emfit's
knowledge. Not a public release, not made or supported by Emfit.** It has run
daily on one household's Home Assistant since July 2026.

> ⚠ **Not a medical device, and not an alarm.** It shows what the Emfit cloud
> reports, about a minute late, and goes quiet whenever the cloud does. Do not
> rely on it for safety monitoring.

Two pieces, HACS-shaped:

- `custom_components/emfit_qs/` — cloud-polling integration. Config flow takes
  the user's Emfit QS email/password, performs the same login the Emfit web
  dashboard uses (`POST https://qs-api.emfit.com/api/v1/login` → bearer JWT,
  ~7-day lifetime), and a single coordinator polls per household at a
  configurable, deliberately polite interval (default 30 s). Entities for
  HR / RR / activity / bed presence (+ HRV where available) plus a rolling
  in-memory buffer served to the card over a websocket command.
- `www/emfit-vitals-card.js` — self-contained Lovelace card (no CDN deps)
  rendering the vitals timeline: HR/RR/activity traces with bed-presence
  shading. uPlot (MIT, `www/vendor-tmp/LICENSE-uPlot.txt`) is inlined, so the
  card loads nothing from the internet.

## Install (manual; there is no HACS listing)

1. Copy `custom_components/emfit_qs/` to `/config/custom_components/emfit_qs/`.
2. Copy `www/emfit-vitals-card.js` to `/config/www/`.
3. Add it as a dashboard resource: Settings → Dashboards → ⋮ → Resources →
   `/local/emfit-vitals-card.js`, type *JavaScript module* (or, for a YAML
   dashboard, under `lovelace: resources:`).
4. Restart Home Assistant (the integration only loads on a core restart).
5. Settings → Devices & services → Add integration → **Emfit QS (Cloud)**. Give
   your Emfit QS email and password and the **device ID**: the long number in
   the device's page URL on qs.emfit.com.
6. Add the card: `type: custom:emfit-vitals-card` (or pick it in the card
   picker and use its editor).

Entities: heart rate, respiratory rate, activity, HRV (RMSSD) and a bed-presence
binary sensor. The poll interval (default 30 s) and the history buffer (1–48 h)
are under the integration's *Configure*.

## Card options

Editable in the card's own visual editor (a schema-driven
`ha-form`, so it looks like a built-in card), or in YAML. Note the editor is only
reachable on **storage-mode** dashboards: a YAML-mode dashboard has no card
dialog at all, since HA won't rewrite a file it didn't author.

| key | default | meaning |
| --- | --- | --- |
| `entry_id` | first entry | which Emfit config entry to read, if several |
| `hours` | `3` | width of the follow-latest window (capped by the integration's buffer) |
| `title` | none | header text |
| `value_size` | `small` | `small` = live value inline on each legend chip, all in the header; `large` = value stacked over its label as a readout tile for wall tablets read at a distance, with the tiles on their own row and the secondary chips + reset moved to a legend strip under the chart (Emfit's arrangement, and it keeps a wide readout row from pushing the reset chip onto a second line) |
| `theme` | `ha` | `ha` = take colours and type from the dashboard's own theme, so the card blends in; `emfit` = Emfit's qs2 palette, terminology and readout tiles (see `docs/visual-language.md`), following HA's light/dark |

Both options are driven by one token layer (CSS custom properties on the host,
mirrored to the chart because uPlot paints to canvas and can't read `var()`), so
a future user-supplied palette means overriding token values rather than adding
another theme branch.

## How the data behaves (learned the hard way)

Measured on one Emfit QS over months of nightly use. Worth knowing before you
build automations on these entities:

- **The cloud is about a minute behind.** Data points reach the cloud ~1 min
  after measurement, so "live" here means "as of a minute ago". Readings older
  than 3 min are blanked rather than shown; an old heart rate says nothing
  about now. HRV comes in ~3-minute epochs that the cloud fills in late.
- **Bed presence lags the person.** Compared
  with a bedroom camera, the mat registers someone getting into bed about a
  minute late (median 63 s) and getting out about half a minute late (median
  32 s, sometimes minutes). The mat appears to confirm presence for a while
  before reporting it. For a wellness view, "within a minute" is fine. If you need
  precise in/out times (for example, counting brief exits), time them with
  another sensor such as a camera and use the mat to confirm.
- **"Not present" means the mat lost the signal, not that the bed is empty.**
  The mat senses contact with a body, not location. Someone who shifts off the
  sensor while still in bed reads as absent: of eight long "absences" checked
  against camera footage, all eight were the person still in bed. Do not build
  a "left the bed" alarm on the presence sensor alone. (These were checked
  before October 2026; device settings and firmware have changed since, and
  the effect has not been measured.)
- **While nobody is on the mat, the cloud's data endpoint answers HTTP 400.**
  The `monitor/{device}/since/…` call returns `400 Incorrect params` for the
  whole time the bed is empty (one device, one week: 311 such errors, roughly one per
  empty-bed stretch). Before v0.2.0 that turned every empty bed into
  *unavailable* entities; now the integration reads presence first and treats
  that 400 as "no session" (buffer kept, presence off).
- **The buffer is in memory.** A Home Assistant restart refetches the whole
  history window from the cloud (chunky at 24–48 h).

## Design tenets


- **Scope is the live view — "what is happening right now."** Overnight sleep
  scoring and staging (N1/N2/N3/REM, sleep-quality reports) are deliberately
  *out* of scope: that is what the Emfit QS web dashboard is for and it is the
  product's own purpose. Staging is also inherently retrospective — it wants
  context windows and whole-night normalisation — so a real-time version would
  be the weakest form of it. This card complements that dashboard rather than
  shadowing it.
- Browsers never talk to Emfit's servers; only the integration does. One
  poller per household regardless of how many dashboards are open.
- The cloud side uses only the API that Emfit's own web app uses, as observed
  in a browser. Local push uses the controller's own REST API setting.
- Credentials live in the HA config entry (server side), never in the browser.

## License

MIT — see [LICENSE](LICENSE). The bundled uPlot is also MIT
(`www/vendor-tmp/LICENSE-uPlot.txt`). "Emfit" and "QS" are Emfit Ltd's
names, used here only to say what this integration talks to.

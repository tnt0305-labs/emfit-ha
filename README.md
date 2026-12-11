# EMFIT QS – Community Integration for Home Assistant

**Status: independently developed and community-maintained (v0.8.0: live
vitals, local push, cloud sleep reports, sleep-history import). The EMFIT name
and logo are used with permission from Emfit Ltd; the integration is not developed, maintained or
supported by Emfit.** It has run daily on one household's Home Assistant since
July 2026. See [Project Status and Disclaimer](#project-status-and-disclaimer).

<!-- ENABLE WHEN LISTED in the default catalogue (hacs/default): uncomment the badge below, and the
     matching block under "## Install". Until then the link would open a repository Home Assistant can't find.
[![Open your Home Assistant instance and open this repository.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tnt0305-labs&repository=emfit-ha&category=integration)
(opens it in your own Home Assistant; details under [Install](#install))
-->

> ⚠ **Not a medical device, and not an alarm.** It shows what the Emfit cloud
> and/or the controller report, up to about a minute late, and goes quiet when
> its sources do. Do not rely on it for safety monitoring.

![The bundled Sleep dashboard: live heart rate, breathing and in-bed state, the vitals card, a past night's sleep report picked from the period strip, with sleep stages, and 30-day trends](https://raw.githubusercontent.com/tnt0305-labs/emfit-ha/main/docs/images/dashboard.png)

*The bundled Sleep dashboard ([set it up in three lines](#a-ready-made-dashboard)), dark theme.*

Two pieces, one install:

- `custom_components/emfit_qs/` — one entry per mat, fed by either or both of:
  - **the Emfit cloud**: the config flow takes the user's Emfit QS
    email/password, performs the same login the Emfit web dashboard uses
    (`POST https://qs-api.emfit.com/api/v1/login` → bearer JWT, ~7-day
    lifetime), and polls at a configurable, deliberately polite interval
    (default 30 s). Adds HRV, and refills the history after an HA restart.
  - **local push**: the controller's REST API setting POSTs each reading to an
    HA webhook (every 20 s at its fastest, and at once on state changes). No
    cloud involved. See *Local push* below.

  Entities for HR / RR / activity / bed presence (+ HRV with the cloud; sleep
  state, heart-rate status and leaving-bed with local push), each
  with a `source` attribute, plus a rolling in-memory buffer served to the
  card over a websocket command.
- `custom_components/emfit_qs/frontend/emfit-vitals-card.js` — self-contained
  Lovelace card (no CDN deps) rendering the vitals timeline: HR/RR/activity
  traces with bed-presence shading. The integration serves it and loads it on
  every dashboard, so there is no resource to add. uPlot (MIT,
  `frontend/LICENSE-uPlot.txt`) is inlined, so the card loads nothing from the
  internet.

## Install

<!-- ENABLE WHEN LISTED (with the badge near the top): replace the "not in the catalogue yet" line below with this block.
[![Open your Home Assistant instance and open this repository.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tnt0305-labs&repository=emfit-ha&category=integration)

The button opens this integration in **your own** Home Assistant: in the built-in
**Marketplace** on Home Assistant 2026.11 and later, in **HACS** before that. (The
first time, my.home-assistant.io asks for your Home Assistant's address.) Then
click **Download**.

Without the button:

- **Home Assistant 2026.11 or later:** Settings → Marketplace, search for
  **EMFIT QS Community**, Download.
- **Earlier versions, with HACS:** HACS, search for **EMFIT QS Community**,
  Download.
-->

The integration is not in the Marketplace/HACS catalogue yet, so add it as a
custom repository for now:

- **Custom repository:** paste `https://github.com/tnt0305-labs/emfit-ha` as type
  *Integration*. On Home Assistant 2026.11 or later: Settings → Marketplace →
  *Add from link* (asks you to sign in to GitHub once). Earlier versions, with
  HACS: HACS → ⋮ → *Custom repositories*. Then download **EMFIT QS Community**.
- **Manual:** copy `custom_components/emfit_qs/` to
  `/config/custom_components/emfit_qs/`.

Then:

1. Restart Home Assistant (the integration only loads on a core restart).
2. If your mat announces itself on the network, Home Assistant shows it under
   Settings → Devices & services → **Discovered**: click **Add**. Otherwise:
   Settings → Devices & services → Add integration → **EMFIT QS Community**, then pick
   *Emfit cloud*, *Emfit cloud and local push*, or *Local push only*. The cloud
   needs your Emfit QS email and password and the **device ID**: the long
   number in the device's page URL on qs.emfit.com. Local push needs the
   controller's serial number.
3. Add the card: `type: custom:emfit-vitals-card` (or pick it in the card
   picker and use its editor). Reload the browser tab once after installing
   or upgrading.

Upgrading from a manual install that used `/local/emfit-vitals-card.js`: remove
that dashboard resource and the file in `/config/www/`. Until you do, the old
copy may load first and win.

Entities: heart rate, respiratory rate, activity, bed presence; HRV (RMSSD)
with the cloud; sleep state, heart-rate status and leaving-bed with
local push. The poll interval, the history buffer (1–48 h) and turning local
push on for an existing cloud entry are under the integration's *Configure*.

## Local push

The controller has a REST API page at `http://<controller-ip>/sleep_config.html`
with a single **Server URL**. Set it to the webhook URL the integration shows
(after setup, and in *Configure*), leave *Use HTTPS* off, save, and press
*Refresh status*: it should say OK. The URL may include a port (tested
2026-11-11). Optional: set a token in the integration and the same value on
the controller as a Bearer token or custom header.

Things to know:

- **One URL.** If something else already receives the push, either point the
  controller at HA instead, or have that receiver forward each reading to the
  webhook.
- **No buffering on the controller.** Readings sent while HA restarts are lost
  (the cloud, if configured, refills the history).
- **Activity is a different number on the two paths.** The local
  `activity_level_estimate` and the cloud's activity are not the same measure,
  so they are never mixed: with the cloud configured, activity comes from the
  cloud; local-only entries use the local value.
- **With both feeds**, the live entity values use the newest fresh reading
  (usually local) and say so in their `source` attribute. The card's history
  is the cloud's points (every 4 s), plus local readings (every 20 s) where the
  cloud has none: in its gaps, and past its newest point until it catches up.
  The two do not share timestamps; HR agrees (same value most of the time,
  median difference 0), RR differs by a few tenths.
- The local feed counts as down after 75 s without a reading (configurable).

## A ready-made dashboard

Want something to start from? Make a new dashboard, open its raw
configuration editor, and replace everything with:

```yaml
strategy:
  type: custom:emfit-qs
```

You get a Sleep view with live vitals, Emfit's latest sleep report and
30-day trends, built from the bundled card and Home Assistant's own cards.
It finds your Emfit entities by itself. Details, and how to make it your
own, are in [docs/dashboard.md](docs/dashboard.md).

## Card options

Editable in the card's own visual editor (a schema-driven
`ha-form`, so it looks like a built-in card), or in YAML. Note the editor is only
reachable on **storage-mode** dashboards: a YAML-mode dashboard has no card
dialog at all, since HA won't rewrite a file it didn't author.

| key | default | meaning |
| --- | --- | --- |
| `entry_id` | first entry | which Emfit config entry to read, if several |
| `source` | `auto` | with both feeds: `auto` = cloud history with local fill (see *Local push*); `cloud` or `local` = that feed only |
| `hours` | `3` | width of the follow-latest window (capped by the integration's buffer); also the presence-period view's fallback when the buffer has no time in bed |
| `default_view` | `period` | what the chart frames when it opens; chips beside the chart switch it at any time. `period` = Emfit's current presence period, from when this stretch in bed began (with the bed empty: the last stretch in the buffer); `10m` / `1h` = that much before the newest reading; `hours` = the `hours` window. All of them follow new readings until you pan or zoom (⟲ Live returns) |
| `title` | none | header text |
| `time_zone` | your HA profile | which zone the times are shown in. Left out, the card follows the **Time zone** setting in your Home Assistant user profile (your browser's zone, or the server's, meaning the zone set for the home under Settings → System → General). To pin one: `browser`, `server`, `UTC`, or a zone name such as `Europe/Helsinki` |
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
  whole time the bed is empty. Before v0.2.0 that turned every empty bed into
  *unavailable* entities; now the integration reads presence first and treats
  that 400 as "no session" (buffer kept, presence off), and after the first
  one asks for data only every 10 minutes until the mat reports someone present
  again.
- **The buffer is in memory.** A Home Assistant restart refetches the whole
  history window from the cloud (chunky at 24–48 h).


## Optional cloud sleep reports

Cloud-enabled entries can invoke `emfit_qs.fetch_sleep_report` to capture
Emfit's latest sleep-period response. The action adds **41 nightly report
sensors** (sleep scores/stages, HRV, overnight heart rate, respiration and
recovery) alongside the existing live sensors, without changing local push
or the Lovelace card. Home Assistant does **not** calculate new sleep
stages or scores. The action is manual by default; no schedule is enabled.

At setup, the integration offers to **import your past month** of reports
once, in the background (ticked by default; go further back any time with
the *Import sleep history* action). It fetches one report every few seconds,
never one it already has, and backs off if Emfit asks it to. Reports are
stored compressed, with a retention option and a purge action.

See [sleep-report documentation](docs/sleep-reports.md) for field provenance,
the history import, privacy, archive location, restart behavior and an
automation example.

## Languages

The integration, the card and the Sleep dashboard follow the language of your
Home Assistant profile and fall back to English. Each language is one small
file per part; [docs/translating.md](docs/translating.md) shows how to add
yours.

## Design tenets


- **The vitals card remains a live view.** It does not derive sleep
  stages or quality scores from live readings. An optional cloud-only action
  can fetch Emfit's retrospective, already-computed sleep report and publish
  its metrics as separate Home Assistant sensors. Sleep classification and
  scores remain Emfit's, not local estimates.
- Browsers never talk to Emfit's servers; only the integration does. One
  poller per household regardless of how many dashboards are open.
- The cloud side uses only the API that Emfit's own web app uses, as observed
  in a browser. Local push uses the controller's own REST API setting.
- Credentials live in the HA config entry (server side), never in the browser.

## Project Status and Disclaimer

<!-- Wording supplied by Emfit Ltd (2026-12-03). Keep it verbatim: change it only with Emfit's agreement. -->

This is an independently developed and community-maintained integration for EMFIT devices and Home Assistant.

For the purposes of this disclaimer, "EMFIT" refers collectively and individually to Emfit Ltd (Finland) and Emfit Corp. (USA).

The EMFIT name and logo are used with permission from Emfit Ltd. This permission does not imply that the integration is developed, maintained, certified or officially supported by either EMFIT company.

EMFIT does not guarantee the integration's functionality, accuracy, availability, security or continued compatibility with EMFIT products, firmware, APIs or Home Assistant.

### Intended Use

This integration is intended for private, personal and non-commercial use in residential environments, including general wellness, informational purposes and non-safety-critical home automation.

It is not designed or validated for professional care, healthcare, institutional use or commercial service provision.

Businesses and organisations interested in integrating EMFIT technology into their products, systems or services should contact EMFIT directly to discuss appropriate commercial integration solutions and agreements.

The integration must not be relied upon for medical monitoring, emergency notifications or safety-critical applications.

Any notifications or automations generated through this integration must remain supplementary to appropriate independent monitoring and alarm arrangements.

### Support and Maintenance

Questions, bug reports and feature requests concerning the integration should be directed to the community project through its GitHub repository.

Neither Emfit Ltd nor Emfit Corp. assumes responsibility for the development, maintenance or technical support of this integration.

### Limitation of Liability

To the fullest extent permitted by applicable law, neither Emfit Ltd nor Emfit Corp. shall be liable for any loss, damage or injury arising from the use of, inability to use, malfunction of, or reliance upon this integration.

Nothing in this disclaimer limits any statutory consumer rights or liability that cannot lawfully be excluded.

### Trademark and Branding

Permission to use the EMFIT name and logo is limited to this specific community project. It does not extend to commercial products, services, distributions or derivative projects. Any such use of EMFIT branding requires separate prior written permission from Emfit Ltd.

This branding permission does not modify the rights granted under the applicable software licence.

## Credits

- [Tomas Blomberg](https://github.com/tomasblomberg): cloud sleep reports
  (the 41 report sensors and their archive), and the review of the Finnish
  translation.

## License

MIT — see [LICENSE](LICENSE). The bundled uPlot is also MIT
(`custom_components/emfit_qs/frontend/LICENSE-uPlot.txt`).

**Forking:** the MIT licence lets you reuse and modify the code freely. The
EMFIT name and logo do not come with it: a fork or derivative project must
remove them (the `brand/` folder, the names in `manifest.json`, `hacs.json`
and this README) unless Emfit Ltd gives you its own written permission. See
*Trademark and Branding* above.

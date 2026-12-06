# Emfit cloud sleep reports (optional)

This addition is **cloud-only**. The existing live-vitals card, local push
webhook and cloud polling behave as before.

## What is published

The integration exposes 41 numerical fields from Emfit's most recently
captured cloud sleep-period response: sleep scores and stages, durations,
awakenings, overnight heart rate and respiration, HRV RMSSD, LF/HF and
recovery metrics. The data is not rescored or restaged in Home Assistant.

- Duration fields are converted from seconds to hours or minutes for display.
- Scores, percentages, HRV and recovery values are copied from Emfit.
- A missing or null field stays unknown, not zero.
- Report sensors retain the last captured value even when live signals go
  stale. The last archive is reloaded when Home Assistant starts.
- Sleep stages are **period aggregates** (counts and durations), not a new
  real-time sleep classification.

These are values from Emfit's latest **period**, not necessarily a
finalized or medically verified night. Emfit may recalculate a period.

**"Latest" means Emfit's last period, deliberately.** If a night is split
(the sleeper gets up and returns to bed), Emfit records separate periods,
and the sensors show whichever one ended last. That is the report exactly as
Emfit gives it; this integration does not stitch periods into a "night".
Every report sensor carries `period_id`, `from_utc` and `to_utc` attributes,
so an automation can always tell which period it is looking at.

**Fields Emfit does not send stay unknown.** All 41 sensors are created for
every cloud entry. A field that is null, or missing from Emfit's response,
leaves its sensor `unknown` rather than removing it, so it fills in if Emfit
starts (or resumes) sending it. Known case: `measured_activity_min` and
`measured_activity_max`. Observations in July 2026 listed `_min`/`_max` for all
four `measured_*` metrics, but responses in December 2026 carry only
`measured_activity_avg`. Emfit's documentation does not cover these cloud
fields, so this may be a change on Emfit's side.

**Some periods come without a sleep analysis.** For some periods Emfit
sends time in bed, bed exits and heart rate but no sleep score, time asleep,
sleep stages, time to fall asleep or awakenings. Those sensors show
`unknown`. Two cases have been seen in the author's data:

- **Short, broken-up periods.** Every period with under about two hours in
  bed and many bed exits (4 of 40 periods).
- **A report fetched soon after the period ended.** A full night (8 hours in
  bed), fetched a few minutes after it ended, came back with a score and
  stages but with every HRV (RMSSD) value 0. The same period then grew by a
  few minutes, and the next fetch returned it with no sleep analysis at all.
  This looks like a period Emfit had not finished processing. Fetching again
  later may return the analysis; that has not been confirmed.

In these reports Emfit sends **sleep efficiency 0** and can send **HRV
(RMSSD) values of 0** (average, morning, evening); the integration passes
them through unchanged, but read them as "not computed", not as measured
zeros. They also appear as zeros on trend graphs. The bundled dashboard
shows a note when the latest report has no sleep analysis.

## Fetch a report

Add an Emfit cloud account (or cloud + local push) through the existing
config flow. Then run the admin action:

`emfit_qs.fetch_sleep_report`

The action accepts optional `config_entry_id`. It can be omitted if exactly
one **cloud-enabled** Emfit entry exists. Local-push-only entries do not
provide cloud sleep reports.

The action is manual by default. To run it each morning, create your own
Home Assistant automation with an appropriate trigger. An example action:

```yaml
actions:
  - action: emfit_qs.fetch_sleep_report
```

The action downloads `presence/{cloud_device_id}/latest` and publishes
new sensor values **only after a successful validated archive write**.
If a fetch fails, the previously captured report remains available.

**One past period.** With `period_id`, the action downloads that period
instead and saves it to the archive. The sensors stay on the latest period,
unless the period asked for is the one they already show. Requests for past
periods are spaced at least 5 seconds apart. The bundled dashboard uses this
when you select a period that has not been downloaded
([dashboard.md](dashboard.md)); the IDs are Emfit's own and you do not need
to type them.

**A period can change its ID while it is still growing.** Emfit was seen
giving one night three IDs in 20 minutes as it extended the period. The
archive keeps every capture; the dashboard lists such a night once, using
the most recently fetched capture.

## Import your history

So your trend graphs don't start empty, the integration can fetch your past
sleep reports once, in the background. With Emfit's permission.

- **At setup**, *Import my past sleep reports* is ticked, with **30 days**.
  Untick it to skip, or change the days.
- **Any time later**, run the action **Emfit QS: Import sleep history**
  (`emfit_qs.import_sleep_history`) with `days` (1–3650) to go further back.
  Reports you already have are never fetched again, so re-running is cheap.
- **Progress** shows on the diagnostic sensor *Sleep history import*
  (state: Importing / Done / Paused / Stopped; attributes: how many, and a
  message). A notification says when it's finished.
- The imported values are added to Home Assistant's **long-term
  statistics**, so history graphs show them. On a brand-new install, Home
  Assistant first needs about an hour to start statistics for the new
  sensors; the import waits for that and adds them then.

How it treats Emfit's servers (and your network):

- One request at a time, about 5–7 seconds apart. A month takes a few
  minutes; a year about an hour.
- It identifies itself honestly (`emfit-qs-homeassistant/<version>`).
- If Emfit says to slow down (HTTP 429) or has trouble (5xx), it waits
  (honouring `Retry-After`), then pauses after repeated failures. A paused
  import resumes after the next restart, or when you run the action again.
  A rejected login stops it immediately.
- With a retention period set, it never imports further back than that,
  so nothing is downloaded only to be deleted again.

Each imported report is dated at the period's **end**, so "latest" stays
the latest and retention treats old nights as old.

## Privacy and storage

Complete response JSON (including time-series data) stays on the local
Home Assistant filesystem under:

`/config/emfit_qs_reports/<cloud_device_id>/`

This folder is *not* published through `/local`. Report file and
subdirectory permissions are restricted. Each distinct response is stored
under a SHA-256 content hash and is not overwritten; later recalculations
receive another filename. Files are gzip-compressed (`.json.gz`, about
60 KB per night; plain `.json` files from earlier versions are compressed
once at startup).

**Retention.** By default every capture is kept forever. To limit the
archive, set *Keep archived cloud sleep reports for (days)* in the
integration's options (Settings > Devices & services > Emfit QS >
Configure); 0 means forever. After each successful fetch, captures older
than that are deleted. The capture just saved or confirmed is never
deleted, so the latest report always survives a restart. Only regular files
named like archive captures are removed: symlinks, other files and folders
in the archive are left alone. Note that this folder lives under `/config`,
so Home Assistant backups include it.

**One-off cleanup.** The action **Emfit QS: Purge old sleep reports**
(`emfit_qs.purge_sleep_reports`, `older_than_days`) deletes older captures
now, by the same rules (the newest is always kept). Neither retention nor
purge touches Home Assistant's long-term statistics, so your trend graphs
keep their history.

Only bounded, known scalar fields and report timestamps are exposed
as sensor states/attributes. No account credentials, device IDs, personal
sleep reports or API tokens are included in this repository.

The retrospective report API is based on observed Emfit cloud responses,
not on-device sleep-state estimates. The local REST push remains untouched.

## Notes for maintainers

- Files: `sleep_report.py` (validation/archive and the period index, pure
  Python and unit tested), `report_state.py` (in-memory state and startup
  restore), `history.py` (the background import and statistics),
  `services.py` (actions), `websocket.py` (the period list and one period's
  values, for the dashboard card), `sensor.py` (41 report sensors + the
  import's progress sensor).
- History: Emfit's `presence/{device}/{period_id}` returns any past period,
  and every report carries `navigation_data`, the index of all periods.
  Emfit agreed to an optional one-time import (2026-12-03). The two scripts
  in `dev/` were the prototype and remain for manual use.
- Changing the cloud report schema should be reviewed against actual Emfit
  responses; unknown fields are archived but are not automatically exposed.
- Data is only fetched when the user asks: the latest report through the
  action (or their own automation), history through the setup checkbox or
  the import action.

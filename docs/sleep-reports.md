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

## Privacy and storage

Complete response JSON (including time-series data) stays on the local
Home Assistant filesystem under:

`/config/emfit_qs_reports/<cloud_device_id>/`

This folder is *not* published through `/local`. Report file and
subdirectory permissions are restricted. Each distinct response is stored
under a SHA-256 content hash and is not overwritten; later recalculations
receive another filename.

**Retention.** By default every capture is kept forever. To limit the
archive, set *Keep archived cloud sleep reports for (days)* in the
integration's options (Settings > Devices & services > Emfit QS >
Configure); 0 means forever. After each successful fetch, captures older
than that are deleted. The capture just saved or confirmed is never
deleted, so the latest report always survives a restart. Only regular files
named like archive captures are removed: symlinks, other files and folders
in the archive are left alone. Note that this folder lives under `/config`,
so Home Assistant backups include it.

Only bounded, known scalar fields and report timestamps are exposed
as sensor states/attributes. No account credentials, device IDs, personal
sleep reports or API tokens are included in this repository.

The retrospective report API is based on observed Emfit cloud responses,
not on-device sleep-state estimates. The local REST push remains untouched.

## Notes for maintainers

- Files: `sleep_report.py` (validation/archive), `report_state.py`
  (in-memory state and startup restore), `services.py` (manual action),
  `sensor.py` (41 report sensors).
- History (developer tools, not part of the integration yet): Emfit's
  `presence/{device}/{period_id}` returns any past period, and every report
  carries `navigation_data`, the index of all periods. Two scripts in `dev/`
  load past periods into the archive (`backfill_sleep_reports.py`) and then
  into HA's long-term statistics (`import_report_statistics.py`), so trend
  charts start with the user's history. Long-time Emfit owners will want
  this; new owners won't need it. Whether it ships, and how (automatic, a
  button, request rate), waits on Emfit's view.
- Changing the cloud report schema should be reviewed against actual Emfit
  responses; unknown fields are archived but are not automatically exposed.
- The archive is opt-in in the sense that data is only fetched after the
  user invokes the action or schedules it explicitly.

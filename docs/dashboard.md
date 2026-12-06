# A ready-made Sleep dashboard

A starting point, not a requirement: one dashboard view that shows the mat
right now, Emfit's latest sleep report, and 30-day trends. It uses the
bundled vitals card plus Home Assistant's own cards, so there is nothing
extra to install, and it finds your Emfit entities by itself, so there are
no entity IDs to type.

## Add it

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch.**
   Name it (for example *Sleep*) and open it.
2. Top right: **✏️ (Edit dashboard) → ⋮ → Raw configuration editor.**
3. Replace everything with:

   ```yaml
   strategy:
     type: custom:emfit-qs
   ```

4. Save, and close the editor.

That's all. The view is built each time it opens, from the entities the
integration created, whatever they are called.

**As a view in a dashboard you already have:** in that dashboard's raw
configuration, add this under `views:`

```yaml
  - strategy:
      type: custom:emfit-qs
```

**More than one Emfit device:** add `entry_id: <config entry id>` under
`type:` to choose which one. Without it, the first Emfit entry is used.

## Make it your own

Open the dashboard editor and choose **Take control**. Home Assistant turns
the generated view into ordinary cards, with your real entity IDs filled in,
that you can rearrange, delete or add to like any other dashboard. The view
then stops updating itself.

## What shows when

Sections appear only when your setup has something to put in them:

| Section | Needs |
| --- | --- |
| Right now: heart rate, breathing, in bed | either feed |
| Right now: HRV | the Emfit cloud |
| Right now: sleep state | local push |
| Latest sleep report, Last 30 days | the Emfit cloud |

## Notes

- **Every number is Emfit's.** The cards only display what the integration
  receives; nothing is rescored or recalculated.
- **Trends start with your history.** If you kept *Import my past sleep
  reports* ticked at setup, the graphs start with the last month. Otherwise
  they start with the first report fetched (the **Fetch latest report**
  button). Home Assistant keeps long-term statistics for every report sensor,
  and the history graphs fall back to them once the recorder has purged the
  raw history (10 days by default), so the 30 days stay.
- **A step lasts until the next report.** A report sensor holds its value
  until a newer report replaces it, so read each step as one period, not one
  calendar day.
- **"Latest" is Emfit's last period**, not a stitched night. The line under
  the fetch button shows the span of time that period covers, from its first
  to its last minute, in your Home Assistant time zone. That span includes
  any time out of bed in between, so it can be longer than *In bed*. See
  [sleep-reports.md](sleep-reports.md).
- **Not for medical use.** See the disclaimer in the [README](../README.md).

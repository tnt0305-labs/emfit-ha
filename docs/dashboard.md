# A ready-made Sleep dashboard

A starting point, not a requirement: one dashboard view that shows the mat
right now, Emfit's sleep reports, and 30-day trends. It uses the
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

At the top of the view is a short notice, worded by Emfit: physiological
values, sleep stages and other derived parameters are algorithmically
generated estimates, and the Sleep Score is a motivational wellness
indicator, not a validated measure of sleep quality or health.

**As a view in a dashboard you already have:** in that dashboard's raw
configuration, add this under `views:`

```yaml
  - strategy:
      type: custom:emfit-qs
```

**More than one Emfit device:** add `entry_id: <config entry id>` under
`type:` to choose which one. Without it, the first Emfit entry is used.

**Times and time zones:** the vitals chart and the sleep reports show times in
the zone chosen under **Time zone** in your Home Assistant user profile: your
browser's, or the server's (the zone set for the home under Settings → System →
General). To pin a zone for this view whoever is looking, add
`time_zone: UTC` under `type:` (or `browser`, `server`, or a zone name such as
`Europe/Helsinki`). That option reaches this integration's own cards; the
tiles and trend graphs are Home Assistant's and always follow the profile.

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
| Sleep reports, Last 30 days | the Emfit cloud |

## Moving between sleep reports

Emfit reports on **periods**: one stretch in bed, from getting in to getting
up for good. A night can be one period or several, and a nap is a period too.
The *Sleep reports* column shows one period at a time and always says which:
its first and last minute in your Home Assistant time zone, and how long that
span is. The span includes any time out of bed in between, so it can be
longer than *In bed*.

- **The strip** has one box for every period Emfit knows about, oldest on the
  left. A taller box is a longer period. Select a box to show that period.
- **Filled boxes** are periods saved in Home Assistant. A paler box is a
  saved period that came without a sleep analysis.
- **Dashed boxes** are periods Emfit lists that have not been downloaded.
  Select one to fetch it; select several and they are fetched one after
  another, a few seconds apart. This needs an administrator account.
- **The arrows** step to the earlier or later saved period.
- **The cloud button** fetches Emfit's latest report, as the
  `emfit_qs.fetch_sleep_report` action does. The integration also fetches it
  by itself after each bed exit (see [sleep-reports.md](sleep-reports.md));
  the button is for when you want it now.

Looking at an older period changes nothing else: the report sensors, and so
your automations and the trend graphs, stay on the latest period. A period
fetched from the strip is saved to the archive but is not added to the trend
graphs; *Import sleep history* does that (see
[sleep-reports.md](sleep-reports.md)).

## Notes

- **Every number is Emfit's.** The cards only display what the integration
  receives; nothing is rescored or recalculated. A value Emfit has not
  calculated is left out, not drawn as zero.
- **Trends start with your history.** If you ticked *Import my past sleep
  reports* at setup, the graphs start with the imported period. Otherwise
  they start with the first report fetched (the **Fetch latest report**
  button). Home Assistant keeps long-term statistics for every report sensor,
  and the history graphs fall back to them once the recorder has purged the
  raw history (10 days by default), so the 30 days stay.
- **A step lasts until the next report.** A report sensor holds its value
  until a newer report replaces it, so read each step as one period, not one
  calendar day.
- **"Latest" is Emfit's last period**, not a stitched night. See
  [sleep-reports.md](sleep-reports.md).
- **Not for medical use.** See the disclaimer in the [README](../README.md).

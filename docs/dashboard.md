# A ready-made Sleep dashboard

A starting point, not a requirement: one dashboard view that shows the mat
right now, Emfit's latest sleep report, and 30-day trends. It uses the
bundled vitals card plus Home Assistant's own cards, so there is nothing
extra to install. Change anything you like afterwards; it's your dashboard.

## Add it

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch.**
   Name it (for example *Sleep*) and open it.
2. Top right: **⋮ → Edit dashboard → ⋮ → Raw configuration editor.**
3. Replace everything with the YAML below.
4. **Find and replace `your_device_id`** with your mat's device ID: the long
   number in your Emfit entity IDs (look up any Emfit entity under
   **Settings → Devices & services → Entities**, for example
   `sensor.emfit_qs_1234567890123456789_heart_rate`).
5. Save.

If you renamed the Emfit device before adding the entities, their IDs carry
your name instead (for example `sensor.bedroom_emfit_qs_..._sleep_score`).
Search the YAML for `emfit_qs_your_device_id` and adjust the prefix to match.

## What needs which feed

| Section | Needs |
| --- | --- |
| Right now: heart rate, breathing, in bed | either feed |
| Right now: HRV | the Emfit cloud |
| Right now: sleep state | local push |
| Last report, trends | the Emfit cloud, and a fetched report (the **Fetch latest report** button) |

A tile whose entity doesn't exist on your setup shows as unavailable; delete it.

## The YAML

```yaml
title: Sleep
views:
  - title: Sleep
    path: sleep
    icon: mdi:bed
    type: sections
    max_columns: 3
    sections:
      # ---- Right now ----
      - type: grid
        cards:
          - type: heading
            heading: Right now
            icon: mdi:bed-outline
          - type: tile
            entity: binary_sensor.emfit_qs_your_device_id_bed_presence
            name: In bed
          - type: tile
            entity: sensor.emfit_qs_your_device_id_sleep_state
            name: Sleep state
          - type: gauge
            entity: sensor.emfit_qs_your_device_id_heart_rate
            name: Heart rate
            min: 30
            max: 120
            needle: true
          - type: gauge
            entity: sensor.emfit_qs_your_device_id_respiratory_rate
            name: Breathing
            min: 0
            max: 30
            needle: true
          - type: tile
            entity: sensor.emfit_qs_your_device_id_hrv_rmssd
            name: HRV (RMSSD)
          - type: custom:emfit-vitals-card
            theme: emfit
            value_size: large
            default_view: period
            grid_options:
              columns: full

      # ---- Latest report ----
      - type: grid
        cards:
          - type: heading
            heading: Latest sleep report
            icon: mdi:file-chart-outline
            badges:
              - type: entity
                entity: sensor.emfit_qs_your_device_id_sleep_score
                show_state: true
          - type: button
            name: Fetch latest report
            icon: mdi:cloud-download-outline
            tap_action:
              action: perform-action
              perform_action: emfit_qs.fetch_sleep_report
            grid_options:
              columns: full
              rows: 1
          - type: tile
            entity: sensor.emfit_qs_your_device_id_sleep_score
            name: Sleep score
          - type: tile
            entity: sensor.emfit_qs_your_device_id_sleep_duration
            name: Asleep
          - type: tile
            entity: sensor.emfit_qs_your_device_id_time_in_bed
            name: In bed
          - type: tile
            entity: sensor.emfit_qs_your_device_id_sleep_efficiency
            name: Efficiency
          - type: tile
            entity: sensor.emfit_qs_your_device_id_sleep_onset_latency
            name: Fell asleep in
          - type: tile
            entity: sensor.emfit_qs_your_device_id_awakenings
            name: Awakenings
          - type: tile
            entity: sensor.emfit_qs_your_device_id_bed_exits
            name: Bed exits
          - type: tile
            entity: sensor.emfit_qs_your_device_id_tosses_and_turns
            name: Tosses and turns
          - type: entities
            title: Sleep stages
            state_color: false
            entities:
              - entity: sensor.emfit_qs_your_device_id_light_sleep_duration
                name: Light
              - entity: sensor.emfit_qs_your_device_id_deep_sleep_duration
                name: Deep
              - entity: sensor.emfit_qs_your_device_id_rem_sleep_duration
                name: REM
              - entity: sensor.emfit_qs_your_device_id_awake_duration
                name: Awake
            grid_options:
              columns: full
          - type: entities
            title: Overnight
            state_color: false
            entities:
              - entity: sensor.emfit_qs_your_device_id_night_heart_rate_average
                name: Heart rate, average
              - entity: sensor.emfit_qs_your_device_id_night_heart_rate_minimum
                name: Heart rate, lowest
              - entity: sensor.emfit_qs_your_device_id_night_respiratory_rate_average
                name: Breathing, average
              - entity: sensor.emfit_qs_your_device_id_night_hrv_rmssd_average
                name: HRV (RMSSD), average
              - entity: sensor.emfit_qs_your_device_id_morning_hrv_rmssd
                name: HRV (RMSSD), morning
              - entity: sensor.emfit_qs_your_device_id_evening_hrv_rmssd
                name: HRV (RMSSD), evening
            grid_options:
              columns: full

      # ---- Trends ----
      - type: grid
        cards:
          - type: heading
            heading: Last 30 days
            icon: mdi:chart-line
          - type: history-graph
            title: Sleep score
            entities:
              - entity: sensor.emfit_qs_your_device_id_sleep_score
                name: Score
            hours_to_show: 720
            grid_options:
              columns: full
          - type: history-graph
            title: Time asleep
            entities:
              - entity: sensor.emfit_qs_your_device_id_sleep_duration
                name: Asleep
              - entity: sensor.emfit_qs_your_device_id_time_in_bed
                name: In bed
            hours_to_show: 720
            grid_options:
              columns: full
          - type: history-graph
            title: Overnight heart rate and HRV
            entities:
              - entity: sensor.emfit_qs_your_device_id_night_heart_rate_average
                name: Heart rate
              - entity: sensor.emfit_qs_your_device_id_night_hrv_rmssd_average
                name: HRV (RMSSD)
            hours_to_show: 720
            grid_options:
              columns: full
```

## Notes

- **Every number is Emfit's.** The cards only display what the integration
  receives; nothing is rescored or recalculated.
- **Trends start when you start fetching reports.** Each fetched report is
  one step on the graphs. Home Assistant keeps long-term statistics for every
  report sensor, and the history graphs fall back to them once the recorder
  has purged the raw history (10 days by default), so the 30 days stay.
- **A step lasts until the next fetch.** A report sensor holds its value
  until a newer report replaces it, so read each step as one period, not one
  calendar day.
- **"Latest" is Emfit's last period**, not a stitched night. See
  [sleep-reports.md](sleep-reports.md).
- **Not for medical use.** See the disclaimer in the [README](../README.md).

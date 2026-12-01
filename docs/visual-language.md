# Emfit qs2 visual language — measured reference

All values below were read from **computed styles** on
`qs2.emfit.com/devices/{id}/monitor` (2026-07-28), not eyeballed from a
screenshot. Purpose: let this card offer an optional Emfit-native look so the
prototype reads as part of the same product family.

**Scope limit — deliberate:** match the *visual language* (palette, type,
terminology, tile anatomy). Do **not** bundle the EMFIT wordmark or logo; those
are trademarks and shipping them in an unblessed community card is what turns a
gift into a problem. Until Emfit says otherwise the card should also carry a
quiet "unofficial / community build" line.

## Theme mechanism

qs2 uses **Tailwind class-based dark mode**, driven by a stored per-user
preference — *not* `prefers-color-scheme` (forcing the media query to light
changed nothing).

- `<html class="dark highcharts-dark">` when dark; body classes are
  `bg-slate-50 text-gray-900 dark:bg-gray-900 dark:text-white`.
- Preference lives in `localStorage` under `qs:user:<userId>:preferences`:
  `{"theme":"dark","locale":"en-US","dateFormat":"DD-MM","timeFormat":"H24",…}`.
- Consequence: the same account shows light in one browser and dark in another.
- Note their defaults if we want to feel native: **24-hour clock**, `DD-MM` dates.

**For this card:** an `emfit` theme should supply *both* palettes and follow
**HA's** own light/dark state, since HA already owns that decision for the
dashboard it sits in.

## Palette — dark

| role | hex | Tailwind |
| --- | --- | --- |
| page background | `#111827` | gray-900 |
| card / panel / chart background | `#1F2937` | gray-800 |
| border, axis line | `#374151` | gray-700 |
| primary value text | `#F3F4F6` | gray-100 |
| legend + axis label text | `#D1D5DB` | gray-300 |
| secondary / tile label text | `#9CA3AF` | gray-400 |

## Palette — light

| role | hex |
| --- | --- |
| page background | `#F8FAFC` (slate-50) |
| card background | `#FFFFFF` |
| card border / input border | `#E5E5E5` |
| muted surface | `#F5F5F5` |
| primary text | `#0A0A0A` / `#111827` |
| secondary text | `#404040` |
| muted text | `#737373` |

Brand accent (focus ring, active device in the sidebar): **`#009999`** teal,
with `#1AB1B1` used for active-item text. The active *nav* item uses a blue
(`#93C5FD`) left border and text — two different accents, so there is no single
"Emfit blue" to key off.

## Series colors — the important part

Tailwind 500-level, identical in both themes, and **the tile icon block reuses
the series color** — that colour-to-metric binding is most of what makes the UI
feel like one system.

| series | hex | Tailwind | render | axis |
| --- | --- | --- | --- | --- |
| Movement | `#8B5CF6` | violet-500 | **column / bars** | right |
| Heart rate | `#EF4444` | red-500 | spline | left |
| Respiratory rate | `#14B8A6` | teal-500 | spline | left |
| HRV | `#22C55E` | green-500 | spline | left |

Axes autoscale (observed 0–96 left, 0–1440 right) — copy the *assignment*
(movement right, vitals left), not the ranges. The right axis carries a rotated
"Movement" title. Grid lines are present but extremely faint.

⚠ **This inverts two of our current colors.** The card inherited the original dashboard's
palette: HR `#38a169` green, RR `#3182ce` blue, MV `#d69e2e` amber, RMSSD
`#e53e3e` red. Emfit uses red for heart rate and green for HRV — nearly the
opposite assignment. Adopting their mapping is the single biggest visual change.

## Typography

- Shell: `"Helvetica Neue", Helvetica, Arial, sans-serif` — a system stack, no
  webfont to load. Body 14px / 20px line height.
- Tile value: **36px / 40px, weight 700**. Tile label: **16px, weight 500**.
- Legend and axis labels: **12.8px, weight 400**.
- ⚠ Their chart axis labels actually render in `Roboto, sans-serif` — the
  Highcharts default leaking through, inconsistent with their own shell. Don't
  copy that part; use the shell stack throughout.

## Tile anatomy

Not a plain stacked tile: each is a **saturated rounded square holding a white
icon** (bed-rotate / heart / lungs) on the left, with **value above label** in a
column to its right. Value on top, label beneath, both centered in their column.
Flat — no shadow. Padding `16px 24px` on the inner flex column; the rounded
corner lives on an outer wrapper. Only three tiles (Movement, Heart rate,
Respiratory rate) — **HRV appears as a trace and in the legend but gets no
tile**.

## Terminology

Use their words: **Movement** (not Activity), **Heart rate**, **Respiratory
rate**, **HRV** (not RMSSD).

## Chart library note

qs2's chart is **Highcharts**. This card is uPlot and should stay that way —
Highcharts is commercially licensed and uPlot is already vendored and working.
Matching the look does not require matching the library; the visual grammar
above (bars for movement, splines for vitals, dual axis, faint grid, bottom
legend) is reproducible in uPlot.

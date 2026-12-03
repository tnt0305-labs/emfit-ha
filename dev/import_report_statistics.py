"""Import archived Emfit sleep periods into HA long-term statistics.

Developer tool, not part of the integration (yet); see
backfill_sleep_reports.py. After a backfill, this makes the report sensors'
statistics (statistics-graph cards, history) start with the archived history
instead of the day the sensors were created. First used 2026-12-02.

Run INSIDE the Home Assistant container with an admin long-lived access token
(Profile > Security > Long-lived access tokens; revoke it afterwards):

    docker exec -i -e HA_TOKEN homeassistant \\
        python3 - --device <cloud device id> dry < dev/import_report_statistics.py

  dry  print what would be imported, import nothing
  run  import through the websocket command recorder/import_statistics

For each archived period and each report sensor: one hourly row at the hour
holding the period's END, mean = min = max = the value the sensor would have
shown (same s -> h/min conversion as sensor.py; nothing else is computed).
Several periods ending in one hour are combined (mean/min/max).

Safety:
- Sensors are found through HA's entity registry by unique id
  "<device>_sleep_report_<field>", so it works whatever the entities are named.
- Only hours BEFORE the earliest statistics row HA already has for these
  sensors are imported, so HA's own rows are never overwritten.
- Statistics metadata (unit, unit_class, mean_type) is copied from HA's
  existing statistics_meta rows; sensors HA has no statistics for are skipped.
- Reads the default SQLite recorder database read-only.
"""
import argparse
import ast
import asyncio
import datetime as dt
import glob
import json
import os
import sqlite3

import aiohttp

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("mode", choices=("dry", "run"))
ap.add_argument("--device", required=True, help="Emfit cloud device id")
ap.add_argument("--config", default="/config", help="HA config dir inside the container")
ap.add_argument("--ws", default="ws://127.0.0.1:8123/api/websocket", help="HA websocket URL")
args = ap.parse_args()
cfg = args.config

# Field -> (divisor, decimals), straight from the integration's sensor table.
tree = ast.parse(open(os.path.join(cfg, "custom_components/emfit_qs/sensor.py"), encoding="utf-8").read())
metrics = next(ast.literal_eval(n.value) for n in ast.walk(tree)
               if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "_REPORT_METRICS")
conv = {key: (div, dec) for key, _name, _icon, _unit, div, dec in metrics}

# Field -> entity_id, through the entity registry's unique ids.
registry = json.load(open(os.path.join(cfg, ".storage/core.entity_registry"), encoding="utf-8"))
uid_prefix = f"{args.device}_sleep_report_"
entity_of = {e["unique_id"][len(uid_prefix):]: e["entity_id"]
             for e in registry["data"]["entities"]
             if e.get("platform") == "emfit_qs" and str(e.get("unique_id", "")).startswith(uid_prefix)}

db = sqlite3.connect(f"file:{os.path.join(cfg, 'home-assistant_v2.db')}?mode=ro", uri=True, timeout=10)
meta = {}
for key, eid in entity_of.items():
    row = db.execute("select id, source, unit_of_measurement, has_sum, name, mean_type, unit_class "
                     "from statistics_meta where statistic_id = ?", (eid,)).fetchone()
    if row:
        meta[key] = dict(zip(("id", "source", "unit_of_measurement", "has_sum", "name",
                              "mean_type", "unit_class"), row), statistic_id=eid)
if not meta:
    raise SystemExit("HA has no statistics for these sensors yet (fetch a report and wait an hour)")
first = db.execute(f"select min(start_ts) from statistics where metadata_id in "
                   f"({','.join('?' * len(meta))})", [m["id"] for m in meta.values()]).fetchone()[0]
cutoff = dt.datetime.fromtimestamp(first, dt.UTC) if first else dt.datetime.now(dt.UTC)

import gzip  # noqa: E402

periods = []
for f in glob.glob(os.path.join(cfg, "emfit_qs_reports", args.device, "report_*.json*")):
    opener = gzip.open if f.endswith(".gz") else open
    with opener(f, "rt", encoding="utf-8") as fh:
        p = json.load(fh)["response"]
    end = p.get("time_end")
    if not isinstance(end, (int, float)):
        continue
    hour = dt.datetime.fromtimestamp(end, dt.UTC).replace(minute=0, second=0, microsecond=0)
    if hour < cutoff:
        periods.append((hour, p))

payloads = []
for key, m in sorted(meta.items()):
    div, dec = conv[key]
    per_hour = {}
    for hour, p in periods:
        v = p.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        per_hour.setdefault(hour, []).append(round(v / div, dec) if div != 1 else v)
    stats = [{"start": h.isoformat(), "mean": sum(vs) / len(vs), "min": min(vs), "max": max(vs)}
             for h, vs in sorted(per_hour.items())]
    if stats:
        payloads.append(({"has_sum": bool(m["has_sum"]), "name": m["name"], "source": m["source"],
                          "statistic_id": m["statistic_id"], "unit_of_measurement": m["unit_of_measurement"],
                          "mean_type": m["mean_type"], "unit_class": m["unit_class"]}, stats))

print(f"{len(entity_of)} report sensors, {len(meta)} with statistics; HA's own rows start "
      f"{cutoff:%Y-%m-%d %H:%MZ}; {len(periods)} archived periods before that; "
      f"{len(payloads)} sensors to import, {sum(len(s) for _m, s in payloads)} hourly rows")
for m, s in payloads:
    if m["statistic_id"].endswith("_sleep_score"):
        print(f"  sleep score: {len(s)} rows, {s[0]['start'][:16]} = {s[0]['max']} ... "
              f"{s[-1]['start'][:16]} = {s[-1]['max']}")
if args.mode == "dry":
    raise SystemExit(0)


async def main():
    async with aiohttp.ClientSession() as http, http.ws_connect(args.ws) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": os.environ["HA_TOKEN"]})
        if (await ws.receive_json()).get("type") != "auth_ok":
            raise SystemExit("HA rejected the token")
        ok = failed = 0
        for i, (m, s) in enumerate(payloads, 1):
            await ws.send_json({"id": i, "type": "recorder/import_statistics", "metadata": m, "stats": s})
            reply = await ws.receive_json()
            if reply.get("success"):
                ok += 1
            else:
                failed += 1
                print("FAILED", m["statistic_id"], reply.get("error"))
        print(f"imported: {ok} ok, {failed} failed (HA writes them through its recorder queue)")


asyncio.run(main())

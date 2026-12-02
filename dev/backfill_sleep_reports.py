"""Backfill past Emfit cloud sleep periods into the emfit_qs report archive.

Developer tool, not part of the integration (yet): whether and how a history
import ships (automatic, a button, rate) waits on Emfit's view. First used
2026-12-02 to load one month for one mat.

Run INSIDE the Home Assistant container (it uses the integration's own
sleep_report.write_report, so files are validated and written exactly like the
fetch_sleep_report action does). Requires at least one normal fetch first: the
period index (navigation_data) is read from the newest archived report.

    docker exec -i -e EMFIT_USER -e EMFIT_PW homeassistant \\
        python3 - --device <cloud device id> probe < dev/backfill_sleep_reports.py

  probe  fetch ONE past period, validate it, print a summary, write nothing
  run    fetch every period that ended in the last --days days (except the
         newest, already archived), --pause seconds apart, and archive each

Each newly saved file's mtime is set to its period's END, so the integration's
restart-restore (newest mtime wins) still picks the real latest report.
Credentials come from the environment (EMFIT_USER / EMFIT_PW), never argv,
and are never printed. Endpoint: GET /api/v1/presence/{device}/{period_id}
(confirmed 2026-12-02).
"""
import argparse
import datetime
import glob
import importlib.util
import json
import os
import time
import urllib.request

ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("mode", choices=("probe", "run"))
ap.add_argument("--device", required=True, help="Emfit cloud device id")
ap.add_argument("--days", type=int, default=31, help="periods that ENDED in the last N days")
ap.add_argument("--pause", type=float, default=5.0, help="seconds between requests (be polite)")
ap.add_argument("--config", default="/config", help="HA config dir inside the container")
args = ap.parse_args()

BASE = "https://qs-api.emfit.com/api/v1"
HDR = {"User-Agent": "emfit-qs-homeassistant (unofficial community integration; history backfill)",
       "Accept": "application/json"}

spec = importlib.util.spec_from_file_location(
    "emfit_sleep_report", os.path.join(args.config, "custom_components/emfit_qs/sleep_report.py"))
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
device = sr.validate_device_id(args.device)


def http(url, body=None, token=None):
    h = dict(HDR)
    if body is not None:
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers=h, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def summary(p):
    hours = lambda k: round(p[k] / 3600, 2) if isinstance(p.get(k), (int, float)) else None
    return (f"{p.get('from_utc')} -> {p.get('to_utc')} score={p.get('sleep_score')} "
            f"asleep={hours('sleep_duration')}h")


now_iso = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat()

files = glob.glob(os.path.join(args.config, sr.ARCHIVE_DIRECTORY, device, "report_*.json"))
if not files:
    raise SystemExit("no archived report yet: run emfit_qs.fetch_sleep_report once first")
newest = json.load(open(max(files, key=os.path.getmtime), encoding="utf-8"))["response"]
latest_id, index = newest["id"], newest["navigation_data"]

token = http(f"{BASE}/login", {"username": os.environ["EMFIT_USER"],
                               "password": os.environ["EMFIT_PW"]})["token"]
cut = time.time() - args.days * 86400
todo = [e for e in index if e["to"] >= cut and e["id"] != latest_id]
print(f"index: {len(index)} periods; ended in the last {args.days} d: {len(todo)} to fetch "
      f"(newest {latest_id[:8]} already archived)")
if not todo:
    raise SystemExit(0)

if args.mode == "probe":
    e = todo[0]
    p = http(f"{BASE}/presence/{device}/{e['id']}", token=token)
    print("probe", e["id"][:8], "->", "id match" if p.get("id") == e["id"] else "ID MISMATCH", "|", summary(p))
    meta = sr.prepare_report(p, device, now_iso())
    print("validates:", meta["schema_status"], meta["device_id_status"], "invalid:", meta["invalid_fields"])
    raise SystemExit(0)

counts = {}
for i, e in enumerate(todo):
    if i:
        time.sleep(args.pause)
    try:
        p = http(f"{BASE}/presence/{device}/{e['id']}", token=token)
        if p.get("id") != e["id"]:
            raise ValueError("response id does not match the requested period")
        r = sr.write_report(args.config, p, device, now_iso())
        if r["result"] == "saved":
            os.utime(r["saved_file"], (e["to"], e["to"]), follow_symlinks=False)
        counts[r["result"]] = counts.get(r["result"], 0) + 1
        print(f"{i + 1:>4}/{len(todo)} {e['id'][:8]} {r['result']:<13} {summary(p)}", flush=True)
    except Exception as err:  # noqa: BLE001 - keep going; the summary reports failures
        counts["error"] = counts.get("error", 0) + 1
        print(f"{i + 1:>4}/{len(todo)} {e['id'][:8]} ERROR {type(err).__name__}: {str(err)[:120]}", flush=True)
print("done:", counts)

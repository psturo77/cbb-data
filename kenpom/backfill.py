"""KenPom API backfill (one-off, Dec 5 2026) for the walk-forward backtest.

usage: python3 kenpom/backfill.py OUT_DIR [limit] [seasons]
Pulls, for each season (KenPom year = the season's ending year, e.g. 2024 = 2023-24):
  teams/<y>.json        teams endpoint (KenPom ids/names, for the ESPN crosswalk)
  preseason/<y>.json    archive with preseason=true
  final/<y>.json        ratings endpoint (end of season / current) - reference only, NEVER a backtest input (leak)
  archive/<date>.json   archive as of each date, Nov 1 - Apr 10 (to today for the current season)
  fanmatch/<date>.json  KenPom's game predictions for each date
Resumable: files already in OUT_DIR are skipped (the workflow restores the encrypted kenpom-data branch first).
Polite: one request every ~2 s, backs off on 429, stops on 401/403.
Prints only counts and HTTP statuses - API data must not appear in the public Action log (KenPom API terms).
"""
import os, sys, json, time, datetime, urllib.request, urllib.error

KEY = os.environ["KENPOM_API_KEY"].strip()
OUT = sys.argv[1]
LIMIT = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].strip() else 0
SEASONS = [int(x) for x in (sys.argv[3] if len(sys.argv) > 3 and sys.argv[3].strip() else "2024,2025,2026,2027").split(",")]
BUDGET = 100 * 60          # seconds; leave time to seal and push
GAP = 2.0
BASE = "https://kenpom.com/api.php"
today = datetime.date.today()


def jobs():
    for y in SEASONS:
        yield f"teams/{y}.json", {"endpoint": "teams", "y": y}
        yield f"preseason/{y}.json", {"endpoint": "archive", "preseason": "true", "y": y}
        if y < today.year + (1 if today.month >= 8 else 0): yield f"final/{y}.json", {"endpoint": "ratings", "y": y}   # finished seasons only
    for y in sorted(SEASONS, reverse=True):          # newest season first
        d, end = datetime.date(y - 1, 11, 1), min(datetime.date(y, 4, 10), today)
        while d <= end:
            s = d.isoformat()
            yield f"archive/{s}.json", {"endpoint": "archive", "d": s}
            yield f"fanmatch/{s}.json", {"endpoint": "fanmatch", "d": s}
            d += datetime.timedelta(days=1)


def get(params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(f"{BASE}?{q}", headers={"Authorization": f"Bearer {KEY}", "Accept": "application/json",
                                                          "User-Agent": "personal CBB model (backtest backfill)"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:300]
    except Exception as e:
        return 0, type(e).__name__.encode()


miss_path = os.path.join(OUT, "misses.json")
misses = json.load(open(miss_path)) if os.path.exists(miss_path) else {}
start = time.time(); n = got = skipped = 0; codes = {}
for rel, params in jobs():
    path = os.path.join(OUT, rel)
    if os.path.exists(path) or rel in misses:
        skipped += 1; continue
    if LIMIT and n >= LIMIT: break
    if time.time() - start > BUDGET: print("time budget used - run again to continue"); break
    for attempt in range(4):
        code, body = get(params); n += 1
        if code == 429:
            time.sleep(60 * (attempt + 1)); continue
        if code >= 500 or code == 0:
            time.sleep(10); continue
        break
    codes[code] = codes.get(code, 0) + 1
    if code in (401, 403):
        print(f"stopped: HTTP {code} on {params['endpoint']} - check the KENPOM_API_KEY secret / subscription"); break
    ok = False
    if code == 200:
        try:
            data = json.loads(body); ok = data not in (None, [], {})
        except ValueError:
            data = None
        if ok:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            json.dump(data, open(path, "w"), separators=(",", ":")); got += 1
    recent = rel.split("/")[-1][:10] >= (today - datetime.timedelta(days=2)).isoformat()   # today's file may just not be posted yet
    if not ok and code in (200, 204, 404) and not recent:
        misses[rel] = code          # no data for that date (e.g. archive gaps, no games) - not retried
    elif not ok:
        print(f"HTTP {code} on {params['endpoint']} - will retry next run")
    if n % 50 == 0:
        print(f"{n} requests, {got} saved, {len(misses)} empty/missing, statuses {codes}, {int(time.time() - start)}s")
    time.sleep(GAP)

json.dump(misses, open(miss_path, "w"), indent=0)
have = {d: len(os.listdir(os.path.join(OUT, d))) for d in ("teams", "preseason", "final", "archive", "fanmatch") if os.path.isdir(os.path.join(OUT, d))}
print(f"done: {n} requests this run, {got} saved, {skipped} already had, statuses {codes}; files now {have}; empty/missing {len(misses)}")

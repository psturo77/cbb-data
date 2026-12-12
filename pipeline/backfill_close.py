"""Backfill each book's last spread before tip-off for games already played (Dec 11 2026, Peter).

usage: python3 backfill_close.py <odds api key> <board-data dir> <out closelines/close_backfill.json> [max calls, default 120]

For every game on the board's slates (board-data: slate_d*.json, board_teams.json) that tipped in the last 8 days and isn't in
<out> yet, asks The Odds API's historical endpoint for the snapshot just before its tip time (one call per distinct tip time,
10 credits each with a bookmakers list), runs oddspull.py on that snapshot with ODDS_NOW set to the snapshot's time (so the
game still counts as upcoming), and keeps each of your books' spread. Output format = board/close (see oddspull.py).
Stops early if the account would drop under the odds loop's credit guard (300 a day to the 1st of next month).
"""
import sys, os, json, glob, shutil, subprocess, tempfile, urllib.request, urllib.error, datetime as dt

KEY, BD, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
MAXC = int(sys.argv[4]) if len(sys.argv) > 4 else 120
HERE = os.path.dirname(os.path.abspath(__file__))
log = lambda *a: print(*a, file=sys.stderr, flush=True)
BOOKS = json.load(open(f"{HERE}/books.json"))["books"]
URL = ("https://api.the-odds-api.com/v4/historical/sports/basketball_ncaab/odds?bookmakers={}&markets=spreads"
       "&oddsFormat=american&date={}&apiKey={}")
now = dt.datetime.now(dt.timezone.utc)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
P = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

have = json.load(open(OUT)) if os.path.exists(OUT) else {"books": [], "g": {}}
G = {}   # gid -> {s, t, rows{book: [Lh, Ph, La, Pa]}}
for gid, e in have.get("g", {}).items():
    if P(e["s"]) >= now - dt.timedelta(days=8):
        G[gid] = dict(s=e["s"], t=e.get("t"), rows={have["books"][b[0]]: b[1:] for b in e.get("b", [])})

games = {}
for f in glob.glob(f"{BD}/slate_d*.json"):
    for g in json.load(open(f)).get("games", []): games[g["id"]] = g
todo = {}
for g in games.values():
    s = P(g["start"])
    if g["id"] in G or g.get("status") == "off" or not (now - dt.timedelta(days=8) <= s <= now): continue
    todo.setdefault(g["start"], []).append(g["id"])
log(f"{sum(map(len, todo.values()))} games to backfill at {len(todo)} tip times")

# a board-like folder for oddspull: slates, teams, teammap, your books
db = tempfile.mkdtemp(); os.makedirs(f"{db}/board")
for f in glob.glob(f"{BD}/slate_d*.json"): shutil.copy(f, db)
shutil.copy(f"{BD}/board_teams.json", f"{db}/board/teams.json")
shutil.copy(f"{HERE}/teammap.json", f"{db}/board/teammap.json")
json.dump({"books": BOOKS}, open(f"{db}/board/prefs.json", "w"))

def guard_ok(left):
    nxt = (now.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return left >= 300 * (nxt.date() - now.date()).days + 20

calls = 0
for start in sorted(todo):
    if calls >= MAXC: log(f"stopped: {MAXC} calls"); break
    at = P(start) - dt.timedelta(seconds=90)
    try:
        req = urllib.request.Request(URL.format(",".join(sorted(BOOKS)), iso(at), KEY), headers={"User-Agent": "CBB-model"})
        with urllib.request.urlopen(req, timeout=60) as r:
            snap = json.load(r); left = int(r.headers.get("x-requests-remaining", "0") or 0)
    except urllib.error.HTTPError as e:
        log(f"{start}: HTTP {e.code} {e.read()[:120]!r}"); break
    calls += 1
    stamp = snap.get("timestamp") or iso(at)
    raw = f"{db}/raw.json"; json.dump(snap.get("data", []), open(raw, "w"))
    out = f"{db}/odds.json"
    subprocess.run([sys.executable, f"{HERE}/oddspull.py", raw, db, out], env=dict(os.environ, ODDS_NOW=stamp),
                   capture_output=True, text=True)
    d = json.load(open(out)) if os.path.exists(out) else {}
    names = d.get("books", [])
    got = 0
    for gid in todo[start]:
        r = (d.get("games") or {}).get(gid)
        if not r or not r.get("q"): continue
        rows = {}
        for side, k in (("sh", 0), ("sa", 1)):
            for x in r["q"].get(side) or []:
                if isinstance(x[2], int) and 0 <= x[2] < len(names):
                    row = rows.setdefault(names[x[2]], [None, None, None, None]); row[2 * k], row[2 * k + 1] = x[0], x[1]
        if rows: G[gid] = dict(s=start, t=r.get("seen") or stamp, rows=rows); got += 1
    log(f"{start}: snapshot {stamp}, {got} of {len(todo[start])} games, credits left {left}")
    if not guard_ok(left): log("stopped: credit guard"); break

books = sorted({b for e in G.values() for b in e["rows"]})
os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
json.dump(dict(updated=iso(now), books=books,
               g={gid: dict(s=e["s"], t=e["t"], b=[[books.index(b)] + v for b, v in sorted(e["rows"].items())]) for gid, e in G.items()}),
          open(OUT, "w"), separators=(",", ":"))
log(f"saved {len(G)} games after {calls} historical calls")

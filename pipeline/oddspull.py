"""Pull odds from every US sportsbook + Pinnacle (The Odds API) and build the board's odds document.

usage: python3 oddspull.py <api key | path to an odds.json already downloaded> <db dir> <out board_odds.json>
<db dir> is where ArtifactData saved the board: slate/d*.json, board/teams.json, board/teammap.json, board/prefs.json,
board/odds.json (any of the last three may be missing). Same logic as the board's "Update odds" button (cbb-board.html):
middle-of-books consensus, best-price frontier per side among YOUR books (board/prefs), first-seen openers, earlier
games kept 14 days, plus: Pinnacle (when it has the game) is the market reference for the line and no-vig price.
Costs 3 credits per pull (spreads only x regions us, us2, eu; totals and moneylines dropped Nov 10 2026).
"""
import sys, os, re, json, glob, urllib.request, urllib.error
import pandas as pd

SRC, DB, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
log = lambda *a: print(*a, file=sys.stderr, flush=True)
URL = ("https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds?regions=us,us2,eu&markets=spreads"
       "&oddsFormat=american&apiKey={}")
load = lambda p, d=None: json.load(open(p)) if os.path.exists(p) else d

if os.path.exists(SRC):
    raw = json.load(open(SRC)); remaining = "?"
else:
    try:
        with urllib.request.urlopen(urllib.request.Request(URL.format(SRC), headers={"User-Agent": "CBB-model"}), timeout=60) as r:
            raw = json.load(r); remaining = r.headers.get("x-requests-remaining", "?")
    except urllib.error.HTTPError as e:
        sys.exit(f"Odds API error HTTP {e.code}: {e.read()[:200]!r}")
log(f"{len(raw)} events from The Odds API (credits left: {remaining})")

# ---- board state
games = {}
for f in glob.glob(f"{DB}/slate/d*.json") + glob.glob(f"{DB}/slate_d*.json"):
    for g in json.load(open(f)).get("games", []): games[g["id"]] = g
teams = [t["t"] for t in (load(f"{DB}/board/teams.json", {}) or {}).get("teams", [])]
teammap = (load(f"{DB}/board/teammap.json", {}) or {}).get("map", {})
prefs = load(f"{DB}/board/prefs.json", {}) or {}
prev_doc = load(f"{DB}/board/odds.json", {}) or {}
prev = prev_doc.get("games", {})
allow = set(prefs["books"]) if isinstance(prefs.get("books"), list) and prefs["books"] else None
if allow is None:   # Dec 11 2026: never fall back to every book - use Peter's five (pipeline/books.json)
    _bf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "books.json")
    if os.path.exists(_bf): allow = set(json.load(open(_bf))["books"])

def norm(s):
    s = str(s or "").lower().replace("&", "and"); s = re.sub(r"[.'’()]", "", s); s = re.sub(r"\bst\b", "state", s)
    return re.sub(r"\s+", " ", s).strip()
tset = set(teams); nidx = {norm(t): t for t in teams}
def team_for(n): return teammap.get(n) or (n if n in tset else nidx.get(norm(n)))

et_day = lambda iso: pd.Timestamp(iso).tz_convert("America/New_York").strftime("%Y-%m-%d")
by_pair = {}
for g in games.values(): by_pair.setdefault(f"{g['home']}|{g['away']}", []).append(g)
def near(lst, day):
    d0 = pd.Timestamp(day)
    for x in lst or []:
        if abs((pd.Timestamp(et_day(x["start"])) - d0).days) <= 1: return x
    return None

payout = lambda p: p / 100 if p > 0 else 100 / -p
implied = lambda p: -p / (-p + 100) if p < 0 else 100 / (p + 100)
def novig(h, a): x, y = implied(h), implied(a); return x / (x + y)
def mid(a):
    s = sorted(x for x in a if x is not None)
    return s[(len(s) - 1) // 2] if s else None
def frontier(opts, d):          # best line first (d=+1 higher is better), keep only prices nobody beats, max 3
    s = sorted(opts, key=lambda o: (-d * o[0], -payout(o[1]))); out, bp = [], -1
    for o in s:
        if payout(o[1]) > bp + 1e-9: out.append(o); bp = payout(o[1])
    return out[:3]
def flip_open(op):
    op = dict(op)
    if op.get("sp") is not None: op["sp"] = -op["sp"]
    if op.get("nvh") is not None: op["nvh"] = round(1 - op["nvh"], 4)
    return op
def looks_flipped(op_sp, sp):
    """opener and current line on opposite sides, ~same size, far apart as signed numbers: stored the other way round"""
    return op_sp is not None and sp is not None and op_sp * sp < 0 and abs(op_sp + sp) <= 2 and abs(op_sp - sp) >= 5
def reorient(op, sh, sp):
    """ESPN can re-designate a neutral-site game's home team after the opener is saved (Nov 26 2026, Baylor/Gonzaga: open +4.5 kept
    for Baylor while the line became Gonzaga -3.5). The opener remembers whose home line it is (h) and is flipped when that changes;
    openers saved before h existed fall back to a size/sign check."""
    if op.get("h") is not None:
        if op["h"] != sh: op = flip_open(op)
    elif looks_flipped(op.get("sp"), sp): op = flip_open(op)
    op["h"] = sh
    return op
def best(a): return max(a, key=lambda x: payout(x[0])) if a else None

books, seen_books, out_games, fresh, unmatched = [], {}, {}, set(), set()
def bidx(t):
    if t not in books: books.append(t)
    return books.index(t)
now = pd.Timestamp(os.environ["ODDS_NOW"]) if os.environ.get("ODDS_NOW") else pd.Timestamp.now(tz="UTC")   # ODDS_NOW: backfill_close.py replays old snapshots
matched = live = 0
for ev in raw:
    for bm in ev.get("bookmakers", []): seen_books[bm["key"]] = bm.get("title", bm["key"])
    h, a = team_for(ev["home_team"]), team_for(ev["away_team"])
    if not h: unmatched.add(ev["home_team"])
    if not a: unmatched.add(ev["away_team"])
    if not h or not a: continue
    if pd.Timestamp(ev["commence_time"]) <= now: live += 1; continue
    day = et_day(ev["commence_time"]); flip = False
    g = near(by_pair.get(f"{h}|{a}"), day)
    if not g:
        g = near(by_pair.get(f"{a}|{h}"), day); flip = g is not None
    if not g: continue
    homeO, awayO = (ev["away_team"], ev["home_team"]) if flip else (ev["home_team"], ev["away_team"])
    SH, SA, OV, UN, MH, MA, NV = [], [], [], [], [], [], []
    pin = {}; nb = 0; upd = None
    for bm in ev.get("bookmakers", []):
        mk = {m["key"]: {o["name"]: o for o in m.get("outcomes", [])} for m in bm.get("markets", [])}
        sp, tt, ml = mk.get("spreads", {}), mk.get("totals", {}), mk.get("h2h", {})
        if bm["key"] == "pinnacle":           # the sharp reference, whether or not it's one of your books
            if homeO in sp and sp[homeO].get("point") is not None: pin["sp"] = sp[homeO]["point"]
            if "Over" in tt and tt["Over"].get("point") is not None: pin["tot"] = tt["Over"]["point"]
            if homeO in ml and awayO in ml: pin["nvh"] = round(novig(ml[homeO]["price"], ml[awayO]["price"]), 4)
        if allow and bm["key"] not in allow: continue
        bi = bidx(bm.get("title", bm["key"])); nb += 1
        upd = max(upd or bm.get("last_update", ""), bm.get("last_update", ""))
        # a 4th element, when the pull has it: the book's bet-slip link for that exact price (includeLinks; Dec 4 2026)
        lk = lambda o: [o["link"]] if isinstance(o.get("link"), str) and o["link"].startswith("https://") else []
        if homeO in sp and sp[homeO].get("point") is not None: SH.append([sp[homeO]["point"], sp[homeO]["price"], bi] + lk(sp[homeO]))
        if awayO in sp and sp[awayO].get("point") is not None: SA.append([sp[awayO]["point"], sp[awayO]["price"], bi] + lk(sp[awayO]))
        if "Over" in tt and tt["Over"].get("point") is not None: OV.append([tt["Over"]["point"], tt["Over"]["price"], bi])
        if "Under" in tt and tt["Under"].get("point") is not None: UN.append([tt["Under"]["point"], tt["Under"]["price"], bi])
        if homeO in ml: MH.append([ml[homeO]["price"], bi])
        if awayO in ml: MA.append([ml[awayO]["price"], bi])
        if homeO in ml and awayO in ml: NV.append(novig(ml[homeO]["price"], ml[awayO]["price"]))
    if not nb: continue
    seen = upd or now.strftime("%Y-%m-%dT%H:%M:%SZ")
    m_sp, m_tot, m_nv = mid([x[0] for x in SH]), mid([x[0] for x in OV]), mid(NV)
    rec = dict(start=g["start"], nb=nb, seen=seen,
               sp=pin.get("sp", m_sp), tot=pin.get("tot", m_tot), nvh=pin.get("nvh", round(m_nv, 4) if m_nv is not None else None),
               spp=mid([x[1] for x in SH]), op=mid([x[1] for x in OV]), up=mid([x[1] for x in UN]),
               mlh=best(MH)[0] if MH else None, mla=best(MA)[0] if MA else None,
               mid=dict(sp=m_sp, tot=m_tot), anchor="Pinnacle" if "sp" in pin else None,
               opt=dict(sh=frontier(SH, 1), sa=frontier(SA, 1), ov=frontier(OV, -1), un=frontier(UN, 1), mh=best(MH), ma=best(MA)),
               q=dict(sh=[x[:3] for x in SH], sa=[x[:3] for x in SA], ov=OV, un=UN, mh=MH, ma=MA))   # every book's quote, for the board's bet detail (bet math uses opt)
    p0 = prev.get(g["id"]); sh = a if flip else h       # the schedule's home team for this game, right now
    rec["open"] = reorient(dict(p0["open"]), sh, rec["sp"]) if p0 and p0.get("open") else dict(sp=rec["sp"], tot=rec["tot"], nvh=rec["nvh"], seen=seen, h=sh)
    out_games[g["id"]] = rec; fresh.add(g["id"]); matched += 1
# Carried-over lines are kept only for games not yet started or started in the last 36 hours (the board's line check
# reads the last line before tip-off). Dec 4 2026: 14 days of finished games (~600 records, ~200 KB) filled the 230 KB
# budget, so every pull since Nov 27 had its per-book prices trimmed off and recs/alerts fell back to ESPN's DraftKings line.
cut = now - pd.Timedelta(days=14); cut_start = now - pd.Timedelta(hours=36)
for gid, r in prev.items():
    if gid not in out_games and r.get("seen") and pd.Timestamp(r["seen"]) > cut and r.get("start") and pd.Timestamp(r["start"]) > cut_start:
        # not in this pull: the books took the line down (or haven't re-posted it). Kept (see above), flagged gone so the board,
        # recs and alerts never price it as a bet (Nov 26 2026: a Washington @ Utah line from Nov 14 showed as a "5 books" bet for days)
        c = dict(r); c.pop("opt", None); c.pop("q", None); c["gone"] = True
        # Dec 11 2026 (Peter): a game that has tipped keeps each book's last spread before tip-off, by book name (qn), for the
        # board's "Spread at your books" table. Names, not indexes: the index list (books) changes from pull to pull.
        if pd.Timestamp(r["start"]) <= now and r.get("q") and "qn" not in c:
            pb = prev_doc.get("books", [])
            nm = lambda q: [[x[0], x[1], pb[x[2]]] for x in q or [] if isinstance(x[2], int) and 0 <= x[2] < len(pb)]
            c["qn"] = dict(sh=nm(r["q"].get("sh")), sa=nm(r["q"].get("sa")), seen=r.get("seen"))
        out_games[gid] = c
# Dec 11 2026 (Peter): every book's last spread before tip-off, kept 8 days for the board's "Spread at your books" table
# (board/close; the odds doc keeps a game only 36 h after tip). Taken from each tipped game's qn; games that tipped before this
# existed come from closelines/close_backfill.json (backfill_close.py, The Odds API's historical snapshots).
# {"books": [names], "g": {game id: {"s": start, "t": line time, "b": [[book index, home line, home price, away line, away price]]}}}
def close_rows(qn):
    rows = {}
    for side, k in (("sh", 0), ("sa", 1)):
        for L, P, bk in qn.get(side) or []:
            r = rows.setdefault(bk, [None, None, None, None]); r[2 * k], r[2 * k + 1] = L, P
    return rows
prev_close = load(f"{DB}/board/close.json", {}) or {}
CL = {}
for src in (prev_close, load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "closelines", "close_backfill.json"), {}) or {}):
    nm = src.get("books", [])
    for gid, e in (src.get("g") or {}).items():
        if gid in CL or not e.get("s") or pd.Timestamp(e["s"]) < now - pd.Timedelta(days=8): continue
        CL[gid] = dict(s=e["s"], t=e.get("t"), rows={nm[b[0]]: b[1:] for b in e.get("b", []) if 0 <= b[0] < len(nm)})
for gid, r in out_games.items():
    if gid not in CL and r.get("qn") and r.get("start"):
        rows = close_rows(r["qn"])
        if rows: CL[gid] = dict(s=r["start"], t=r["qn"].get("seen") or r.get("seen"), rows=rows)
cbooks = sorted({b for e in CL.values() for b in e["rows"]})
close_doc = dict(updated=now.strftime("%Y-%m-%dT%H:%M:%SZ"), books=cbooks,
                 g={gid: dict(s=e["s"], t=e["t"], b=[[cbooks.index(b)] + v for b, v in sorted(e["rows"].items())]) for gid, e in CL.items()})
json.dump(close_doc, open(os.path.join(os.path.dirname(os.path.abspath(OUT)), "board_close.json"), "w"), separators=(",", ":"))
doc = dict(loaded=now.strftime("%Y-%m-%dT%H:%M:%SZ"), file="cloud pull", books=books,
           book=books[0] if len(books) == 1 else f"{len(books)} books",
           # keep books seen in earlier pulls too: since Nov 21 the pull asks only for your books + Pinnacle (1 credit instead of 3)
           allBooks=sorted([dict(k=k, t=t) for k, t in {**{x["k"]: x["t"] for x in prev_doc.get("allBooks", [])}, **seen_books}.items()], key=lambda x: x["t"]),
           games=out_games, unmatched=sorted(unmatched), matched=matched, source="cloud")
size = lambda: len(json.dumps(doc))
# over budget: drop carried-over lines first (oldest game first), then per-book detail for the games furthest out
for gid in sorted([i for i in out_games if i not in fresh], key=lambda i: out_games[i]["start"]):
    if size() <= 230000: break
    del out_games[gid]
far = sorted(fresh, key=lambda i: out_games[i]["start"], reverse=True)
for gid in far:
    if size() <= 230000: break
    out_games[gid].pop("q", None)
for gid in far:
    if size() <= 230000: break
    out_games[gid].pop("opt", None)
json.dump(doc, open(OUT, "w"), separators=(",", ":"))
pins = sum(1 for i in fresh if out_games[i].get("anchor"))
log(f"matched {matched} of {len(raw) - live} upcoming games from {len(books)} books ({pins} with Pinnacle); "
    f"{len(unmatched)} unmatched names; {size() // 1024} KB")
print(remaining)

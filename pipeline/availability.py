"""Official conference availability reports (Big Ten, Big 12, SEC, ACC, Big East, A-10, MVC via the HD Intelligence widget),
matched to board players and upcoming games. Used by injuries.py (Dec 5 2026).

Input: the avail-data branch's raw/<conf>.json (avail/avail_pull.py saves the widget's public get-publish-public response
every 20 min). Live shape (seen Dec 5 2026, Big Ten): {report_id: {ReportType: "Initial" | "Game Day" | "Report Pending",
publishDate, postedTime, games: [team block, team block]}}; team block = {teamName, teamDisplayName, rows: [{name: " #12 First
Last", status: "Out" | "Questionable" | "Available"}]}.
Teams are identified by roster overlap with board/players (no name tables to maintain). Reports dated more than 1 day from
the game are ignored.
"""
import os, re, glob, json, unicodedata
import pandas as pd

SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm(name):
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"#\s*\d+", " ", s); s = re.sub(r"[^a-z ]", " ", s)
    return " ".join(w for w in s.split() if w not in SUFFIX)


def reports(raw_dir):
    """[(conf, publishDate, report type, [team block, team block])] from every raw/<conf>.json"""
    out = []
    for f in sorted(glob.glob(f"{raw_dir}/*.json")):
        conf = os.path.basename(f)[:-5]
        try: d = json.load(open(f))
        except Exception: continue
        if not isinstance(d, dict): continue
        for rid, r in d.items():
            if not isinstance(r, dict) or not isinstance(r.get("games"), list) or len(r["games"]) != 2: continue
            if not any(isinstance(b, dict) and b.get("rows") for b in r["games"]): continue      # "Report Pending"
            out.append((conf, str(r.get("publishDate") or "")[:10], r.get("ReportType", ""), r["games"]))
    return out


def team_of(block, players):
    """board/players team id whose roster shares the most names with this report block (needs 3+)"""
    names = {norm(x.get("name", "")) for x in block.get("rows", [])} - {""}
    best, hits = None, 0
    for tid, t in players["teams"].items():
        k = len(names & {norm(p[1]) for p in t["p"]})
        if k > hits: best, hits = tid, k
    return best if hits >= 3 else None


def by_game(raw_dir, players, games):
    """{game_id: {"home": [(name, status)], "away": [...], "conf", "type", "date"}} for upcoming slate games that have a
    report. games: slate game dicts (id, start, home, away). Latest report per game wins (Game Day over Initial)."""
    byname = {t["n"]: tid for tid, t in players["teams"].items()}
    idx = {}
    for g in games:
        h, a = byname.get(g["home"]), byname.get(g["away"])
        if h and a: idx[(h, a)] = g; idx[(a, h)] = g
    out, rank = {}, {"Initial": 1, "Game Day": 2}
    for conf, day, typ, blocks in reports(raw_dir):
        t1, t2 = team_of(blocks[0], players), team_of(blocks[1], players)
        g = idx.get((t1, t2)) if t1 and t2 else None
        if g is None: continue
        gday = pd.Timestamp(g["start"]).tz_convert("America/New_York").strftime("%Y-%m-%d")
        if day and abs((pd.Timestamp(gday) - pd.Timestamp(day)).days) > 1: continue
        prev = out.get(g["id"])
        if prev and rank.get(prev["type"], 0) > rank.get(typ, 0): continue
        hb, ab = (blocks[0], blocks[1]) if t1 == byname.get(g["home"]) else (blocks[1], blocks[0])
        rows = lambda b: [(re.sub(r"^\s*#\s*\d+\s*", "", x.get("name", "")).strip(), x.get("status", "")) for x in b.get("rows", [])]
        out[g["id"]] = dict(home=rows(hb), away=rows(ab), conf=conf, type=typ, date=day)
    return out

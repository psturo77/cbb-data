"""Team details for the board's Ratings tab (Dec 6 2026, Peter: tap a team for ranking, stats, KenPom; conference filter; records).

enrich(team_rows, teams_df, SRC, IN, today) adds, per board team row (keyed by the ESPN display name in row["t"]):
  cf    conference (full name)               ap   AP poll rank (latest game ESPN lists; absent if unranked)
  r     [W, L] all games                     cr   [W, L] conference games
  hr/rr/nr  [W, L] home / road / neutral     l5   [W, L] last five        sk  streak, e.g. "W3"
  ats   [W, L, P] vs the DraftKings closing spread (lines.csv)
  sos   average model rating of Division I opponents played; sr = its rank (1 = hardest)
  pg    [points per game, allowed per game] over all games (same games as the record), then FG%, 3P%, rebound margin and
        turnover margin per game from the model's team table (box scores, games against Division I teams)
  kp    KenPom (kenpom.com) as of the latest daily snapshot on or before today:
        [rank, AdjEM, AdjO, AdjO rank, AdjD, AdjD rank, tempo, tempo rank, preseason rank]; kd = snapshot date
  co    head coach (KenPom teams list)
Everything is best effort: any part that can't be built is left out, and the board shows only what's there.
KenPom data (kenpom.com API) is personal-use only: it lands only in the sealed board files, never in a public file or log.
"""
import os, re, glob, json
import pandas as pd

CONF = {"ACC": "ACC", "B10": "Big Ten", "B12": "Big 12", "SEC": "SEC", "BE": "Big East", "P12": "Pac-12", "MWC": "Mountain West",
        "WCC": "WCC", "A10": "Atlantic 10", "Amer": "American", "MVC": "Missouri Valley", "CUSA": "Conference USA", "MAC": "MAC",
        "SB": "Sun Belt", "CAA": "CAA", "Horz": "Horizon", "Ivy": "Ivy", "MAAC": "MAAC", "ASun": "ASUN", "BSky": "Big Sky",
        "BSth": "Big South", "BW": "Big West", "MEAC": "MEAC", "NEC": "NEC", "OVC": "Ohio Valley", "Pat": "Patriot", "SC": "Southern",
        "Slnd": "Southland", "Sum": "Summit", "SWAC": "SWAC", "WAC": "WAC", "AE": "America East", "ind": "Independent"}


def _wl(xs):
    return [int(sum(1 for x in xs if x > 0)), int(sum(1 for x in xs if x < 0))]


def _latest(path_glob, on_or_before):
    fs = sorted(f for f in glob.glob(path_glob) if os.path.basename(f)[:-5] <= on_or_before)
    return fs[-1] if fs else None


def enrich(rows, teams, SRC, IN, today, log=print):
    names = {r["t"] for r in rows}
    files = sorted(glob.glob(f"{SRC}/schedules/parquet/mbb_schedule_*.parquet"), key=lambda f: int(re.search(r"_(\d{4})\.parquet$", f).group(1)))
    S = pd.read_parquet(files[-1]); season = int(re.search(r"_(\d{4})\.parquet$", files[-1]).group(1))
    S["d"] = pd.to_datetime(S.game_date).dt.strftime("%Y-%m-%d")
    S = S[S.d <= today.strftime("%Y-%m-%d")]
    # ESPN id <-> board name (board names are ESPN display names)
    id_of = {}
    for side in ("home", "away"):
        for i, n in zip(S[f"{side}_id"], S[f"{side}_display_name"]):
            if n in names: id_of.setdefault(n, int(i))
    name_of = {v: k for k, v in id_of.items()}
    # KenPom: conference, ratings, preseason rank, coach
    kp, kd, pre, coach, conf_of = {}, None, {}, {}, {}
    KP_DIR = os.environ.get("KP_DIR", "")
    if KP_DIR and os.path.isdir(f"{KP_DIR}/archive"):
        M = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "kenpom_map.json")))
        f = _latest(f"{KP_DIR}/archive/*.json", today.strftime("%Y-%m-%d"))
        if f:
            kd = os.path.basename(f)[:-5]
            for x in json.load(open(f)):
                i = M.get(x["TeamName"])
                if i is None or int(x.get("Season", season)) != season: continue
                n = name_of.get(int(i))
                if not n: continue
                conf_of[n] = CONF.get(x.get("ConfShort"), x.get("ConfShort"))
                kp[n] = [int(x["RankAdjEM"]), round(float(x["AdjEM"]), 1), round(float(x["AdjOE"]), 1), int(x["RankAdjOE"]),
                         round(float(x["AdjDE"]), 1), int(x["RankAdjDE"]), round(float(x["AdjTempo"]), 1), int(x["RankAdjTempo"])]
        pf = f"{KP_DIR}/preseason/{season}.json"
        if os.path.exists(pf):
            for x in json.load(open(pf)):
                i = M.get(x["TeamName"]); n = name_of.get(int(i)) if i is not None else None
                if n: pre[n] = int(x["RankAdjEM"])
        tf = f"{KP_DIR}/teams/{season}.json"
        if os.path.exists(tf):
            for x in json.load(open(tf)):
                i = M.get(x["TeamName"]); n = name_of.get(int(i)) if i is not None else None
                if n and x.get("Coach"): coach[n] = x["Coach"]
    # games played
    done = S[S.status_type_completed.astype(bool) & S.home_score.notna() & S.away_score.notna()].sort_values(["d", "game_id"])
    lines = {}
    lp = f"{IN}/lines.csv"
    if os.path.exists(lp):
        L = pd.read_csv(lp)
        for g, sp, hid in zip(L.game_id, L.spread_close, L.home_id):
            if pd.notna(sp) and pd.notna(hid): lines[str(int(g))] = (float(sp), int(hid))
    net = dict(zip(teams.index, teams.Net)) if "Net" in teams else {}
    per = {n: [] for n in names}
    for g in done.itertuples():
        hs, as_ = float(g.home_score), float(g.away_score)
        if hs == as_: continue
        hn, an = g.home_display_name, g.away_display_name
        cf = g.conference_competition
        cgame = bool(cf) if pd.notna(cf) else (hn in conf_of and conf_of.get(hn) == conf_of.get(an))
        sp = lines.get(str(g.game_id))
        hl = None if sp is None else (sp[0] if sp[1] == int(g.home_id) else -sp[0])   # closing spread from the home team's side
        for me, opp, m, where in ((hn, an, hs - as_, "n" if g.neutral_site else "h"), (an, hn, as_ - hs, "n" if g.neutral_site else "r")):
            if me not in per: continue
            ats = None if hl is None else (m + (hl if me == hn else -hl))
            per[me].append(dict(m=m, w=where, c=cgame, ats=ats, opp=opp, pf=hs if me == hn else as_, pa=as_ if me == hn else hs))
    sos = {}
    for n, gs in per.items():
        o = [net[x["opp"]] for x in gs if x["opp"] in net]
        if o: sos[n] = sum(o) / len(o)
    sos_rank = {n: i + 1 for i, (n, _) in enumerate(sorted(sos.items(), key=lambda kv: -kv[1]))}
    # AP rank: the team's most recent listing (latest game, played or scheduled today)
    ap = {}
    for g in S.sort_values("d").itertuples():
        for side in ("home", "away"):
            n = getattr(g, f"{side}_display_name"); r = getattr(g, f"{side}_current_rank")
            if n in names and pd.notna(r): ap[n] = int(r)
    stats = {}
    for c in ("ppg", "opp", "fg", "fg3", "reb", "to"):
        if c not in teams: break
    else:
        for n, r in teams.iterrows():
            stats[n] = [round(float(r.fg) * 100, 1), round(float(r.fg3) * 100, 1), round(float(r.reb), 1), round(float(r.to), 1)]
    for row in rows:
        n = row["t"]; gs = per.get(n, [])
        if n in conf_of: row["cf"] = conf_of[n]
        if 1 <= ap.get(n, 99) <= 25: row["ap"] = ap[n]
        if gs:
            ms = [x["m"] for x in gs]
            row["r"] = _wl(ms); row["cr"] = _wl([x["m"] for x in gs if x["c"]])
            row["hr"], row["rr"], row["nr"] = (_wl([x["m"] for x in gs if x["w"] == k]) for k in ("h", "r", "n"))
            row["l5"] = _wl(ms[-5:])
            k = 1
            while k < len(ms) and (ms[-k - 1] > 0) == (ms[-1] > 0): k += 1
            row["sk"] = ("W" if ms[-1] > 0 else "L") + str(k)
            a = [x["ats"] for x in gs if x["ats"] is not None]
            if a: row["ats"] = _wl(a) + [int(sum(1 for x in a if x == 0))]
        if n in sos: row["sos"], row["sr"] = round(sos[n], 1), sos_rank[n]
        if gs and n in stats:
            row["pg"] = [round(sum(x["pf"] for x in gs) / len(gs), 1), round(sum(x["pa"] for x in gs) / len(gs), 1)] + stats[n]
        if n in kp: row["kp"] = kp[n] + ([pre[n]] if n in pre else [])
        if n in coach: row["co"] = coach[n]
    if kd:
        for row in rows:
            if "kp" in row: row["kd"] = kd
    log(f"team info: {sum('r' in r for r in rows)} records, {sum('cf' in r for r in rows)} conferences, "
        f"{sum('kp' in r for r in rows)} KenPom, {sum('ap' in r for r in rows)} AP-ranked, {sum('ats' in r for r in rows)} ATS")
    return rows

"""The board's Bets-tab math in Python (keep in step with cbb-board.html): fair line, win chances, edge, stake, timing."""
from math import erf, sqrt
import re
import pandas as pd
# ---- the board's constants (keep in step with cbb-board.html)
# openEarly: raised to 0.4 and put back to 0.15 the same evening (Dec 5 2026; same on the board) - the early-bet gain came from bad
# ESPN openers (4+ pt moves to the close); on clean openers early bets at 0.4 lost (-5.2% ROI, CLV +0.79).
# openMiss 1.0 -> 0.5 (Dec 5 2026 audit; same on the board): live Miss-driven recs 24-31 (-21%, beat close 38%); clean-opener backtest
# 2024-27: 1,191 bets +6.4%, beat close 67% vs 2,158 +5.2%, 58% at 1.0. Also matches the weight of official-report adjustments.
# open and openMiss 0.5 -> 0.25 (Dec 16 2026, Peter OK'd; same on the board): on the full live ledger the model's lean did not pay at
# bettable lines (312 later-season spread recs: lean 2.4 pts, result -0.3 +/- 0.6 vs the market line; 5%+ edges at 0.5 went 51-72).
W = dict(open=0.25, close=0.15, openEarly=0.15, closeEarly=0.0, tot=0.25, totEarly=0.2, openMiss=0.25)
# openMiss (Nov 21 2026): the missing-players term (slate field pmiss) counts in full against early lines - the market prices only
# ~40% of it by the close but results show all of it (2023-26 openers, edge 1.5+: 814-584 vs 393-292). Same as the board's W.
CAP, CAP_TOT, MIN_EV = 6.0, 10.0, 0.02
TOT_STAKE = 0.5    # totals staked at half (same as the board): small, over-heavy test sample; back to 1 if live CLV holds up
MARKETS = {"spread"}   # bet types the board recommends and alerts (totals and moneylines switched off Nov 10 2026; add "total"/"ml" to restore)
KELLY = 0.125      # stake = Kelly fraction (board default 'Cautious' 1/8, cap 1.5u; 'Standard' 1/4, cap 3u)
EV_STAKE_CAP = 0.08  # Dec 5 2026 review: stakes stop growing above an 8% edge (live 10%+ recs 14-26); same as the board
Phi = lambda x: 0.5 * (1 + erf(x / sqrt(2)))
payout = lambda p: p / 100 if p > 0 else 100 / -p
implied = lambda p: -p / (-p + 100) if p < 0 else 100 / (p + 100)
def novig(h, a):
    if h is None or a is None: return None
    x, y = implied(h), implied(a); return x / (x + y)
def chances(mean, need, sd):
    x = mean - need
    if abs(need - round(need)) < 1e-9: return Phi((x - 0.5) / sd), Phi((-x - 0.5) / sd)
    w = Phi(x / sd); return w, 1 - w


# A book's head start over the market line (Pinnacle, or the books' median) is credited in full up to OFF_FULL pts and at OFF_K beyond.
# Live rec ledger, Nov 1-13 (102 graded spreads): lines up to 1 pt better than the market went 36-27 and closed +1.9 pts our way;
# lines 1.5+ pts better went 16-21 and closed only +0.9 - the extra head start didn't hold up. So those lines are priced as if
# 1 pt better, not skipped. Same as the board's credLine. Refit at the reviews (Nov 16, 200+ spreads).
OFF_FULL, OFF_K = 1.0, 0.0
def off_market(market, side, L, o):
    if market == "spread" and o.get("sp") is not None: return L - o["sp"] if side == "home" else L + o["sp"]
    if market == "total" and o.get("tot") is not None: return o["tot"] - L if side == "over" else L - o["tot"]
    return None
def cred_cut(market, side, L, o):
    v = off_market(market, side, L, o)
    return (1 - OFF_K) * (v - OFF_FULL) if v is not None and v > OFF_FULL + 1e-9 else 0.0
def credited_line(market, side, L, o):
    """the line used to price a bet: the book's line, less any head start over the market beyond OFF_FULL pts"""
    x = cred_cut(market, side, L, o)
    return L if not x else (L + x if market == "total" and side == "over" else L - x)


def fair(g, o, sdm=11.2):
    """The board's fair numbers for a game at odds record o: fair home margin, fair total, fair home win chance."""
    seen, start = pd.Timestamp(o["seen"]), pd.Timestamp(g["start"])
    tw = max(0.0, min(1.0, ((start - seen).total_seconds() / 3600 - 1) / 11))
    wo, wc = (W["openEarly"], W["closeEarly"]) if g.get("early") else (W["open"], W["close"])
    wsp, wt = wc + (wo - wc) * tw, (W["totEarly"] if g.get("early") else W["tot"]) * tw
    mi = g.get("pmiss") or 0.0; wm = wsp if g.get("early") else W["close"] + (W["openMiss"] - W["close"]) * tw
    fm = ph = ft = None
    if o.get("sp") is not None:
        mkt = -o["sp"]; d = max(-CAP, min(CAP, g["pm"] - mi - mkt)); fm = mkt + wsp * d + wm * mi
        nv = o.get("nvh") if o.get("nvh") is not None else novig(o.get("mlh"), o.get("mla"))
        if nv is not None: ph = min(0.995, max(0.005, nv + wsp * (Phi((mkt + d) / sdm) - Phi(mkt / sdm)) + wm * (Phi((mkt + mi) / sdm) - Phi(mkt / sdm))))
    if o.get("tot") is not None and g.get("pt") is not None:
        ft = o["tot"] + wt * max(-CAP_TOT, min(CAP_TOT, g["pt"] - o["tot"]))
    return fm, ft, ph


def sd_for(o, sdm=11.2, sdt=16.7):
    """per-game uncertainty (same as the board's sdFor): lopsided games and high totals swing more"""
    sp = abs(o["sp"]) if o.get("sp") is not None else 0.0; tot = o["tot"] if o.get("tot") is not None else 150.0
    return sdm * (1 + 0.0063 * max(sp - 10, 0)), sdt * max(0.92, min(1.06, 1 + 0.0042 * (tot - 150)))


def bets_for(g, o, sdm=11.2, sdt=16.7, books=None):
    """Every bet on offer, best first: at the best prices among your books when o has them (o["opt"], from the
    all-books pull; books = that pull's book names), otherwise at o's single-book prices (ESPN)."""
    if o.get("gone"): return []          # a line the books took down is not a bet (same as the board)
    sdm, sdt = sd_for(o, sdm, sdt)
    fm, ft, ph = fair(g, o, sdm)
    # Only prices at a named book are bets (Dec 4 2026, same as the board): the pull's per-book prices (opt), or a single-book record's
    # own book (ESPN's DraftKings line). Never the books' middle line or an "N books" label.
    has_opt = bool(o.get("opt")); opt, books = o.get("opt") or {}, books or []
    bk = lambda i: (books[i] if i is not None and 0 <= i < len(books) else "") if has_opt else o.get("book", "")
    def opts(k, fb):
        xs = (opt.get(k) or []) if has_opt else ([fb] if fb and None not in fb[:2] else [])
        return [(x[0], x[1], x[2] if len(x) > 2 else None) for x in xs]
    out = []
    if fm is not None:
        for L, P, i in opts("sh", [o.get("sp"), o.get("spp") or -110]):
            w_, l_ = chances(fm, -credited_line("spread", "home", L, o), sdm); out.append(dict(market="spread", side="home", line=L, price=P, book=bk(i), p=w_, ev=w_ * payout(P) - l_, cut=cred_cut("spread", "home", L, o)))
        for L, P, i in opts("sa", [-o["sp"], o.get("spa") or o.get("spp") or -110]):
            w_, l_ = chances(-fm, -credited_line("spread", "away", L, o), sdm); out.append(dict(market="spread", side="away", line=L, price=P, book=bk(i), p=w_, ev=w_ * payout(P) - l_, cut=cred_cut("spread", "away", L, o)))
    if ph is not None:
        for side, x, q in (("home", opt.get("mh") if has_opt else ([o["mlh"], None] if o.get("mlh") is not None else None), ph),
                           ("away", opt.get("ma") if has_opt else ([o["mla"], None] if o.get("mla") is not None else None), 1 - ph)):
            if x and -400 <= x[0] <= 300:
                out.append(dict(market="ml", side=side, line=0.0, price=x[0], book=bk(x[1]), p=q, ev=q * payout(x[0]) - (1 - q)))
    if ft is not None:
        for L, P, i in opts("ov", [o.get("tot"), o.get("op") or -110]):
            w_, l_ = chances(ft, credited_line("total", "over", L, o), sdt); out.append(dict(market="total", side="over", line=L, price=P, book=bk(i), p=w_, ev=w_ * payout(P) - l_, cut=cred_cut("total", "over", L, o)))
        for L, P, i in opts("un", [o.get("tot"), o.get("up") or -110]):
            w_, l_ = chances(-ft, -credited_line("total", "under", L, o), sdt); out.append(dict(market="total", side="under", line=L, price=P, book=bk(i), p=w_, ev=w_ * payout(P) - l_, cut=cred_cut("total", "under", L, o)))
    out = [b for b in out if b["book"] and not re.fullmatch(r"\d+ books", str(b["book"]))]
    for b in out:
        b["units"] = (TOT_STAKE if b["market"] == "total" else 1.0) * max(0.0, min(12 * KELLY, 100 * KELLY * min(b["ev"], EV_STAKE_CAP) / payout(b["price"])))
        if o.get("anchor"):        # a book 1+ pt better for you than Pinnacle
            v = (b["line"] - o["sp"] if b["side"] == "home" else b["line"] + o["sp"]) if b["market"] == "spread" else \
                (o["tot"] - b["line"] if b["side"] == "over" else b["line"] - o["tot"]) if b["market"] == "total" else None
            if v is not None and v >= 1 - 1e-9: b["off"] = v
    # bad-data guard only: a line more than SUS_SP (5 pts) better than the market on a spread (7 on a total) is a feed error, not a bet (same as the board)
    def off_by(b):
        if b["market"] == "spread" and o.get("sp") is not None: return b["line"] - o["sp"] if b["side"] == "home" else b["line"] + o["sp"]
        if b["market"] == "total" and o.get("tot") is not None: return o["tot"] - b["line"] if b["side"] == "over" else b["line"] - o["tot"]
        return None
    out = [b for b in out if b["market"] in MARKETS and ((off_by(b) is None) or off_by(b) <= (SUS_TOT if b["market"] == "total" else SUS_SP))]
    # where a spread bet's edge comes from (Nov 24 2026; same as the board's priced): mp = the fair line's lean toward this side vs the
    # market line, bp = this line's head start over the market, credited up to OFF_FULL. lead = the model's lean is the bigger part.
    for b in out:
        if b["market"] == "spread" and o.get("sp") is not None and fm is not None:
            mp = (fm + o["sp"]) if b["side"] == "home" else -(fm + o["sp"])
            b["mp"], b["bp"] = round(mp, 3), round(min(off_by(b), OFF_FULL), 3); b["lead"] = mp > b["bp"]
    return sorted(out, key=lambda b: -b["ev"])

# Bad-data guard only (Nov 14 2026, replacing the 1-pt cutoff earlier that day): gaps under this are priced with credited_line, not
# skipped. Same as the board's SUS_SP / SUS_TOT.
SUS_SP, SUS_TOT = 5.0, 7.0

CAL_MIN = 20
def market_cal(games, odds_games, min_n=CAL_MIN):
    """Early-season market calibration (same as the board's recal): the median gap between the model and the market over
    early-season games with odds - spread (home margin, non-neutral games) and total. 0 when fewer than min_n games."""
    sp, tt = [], []
    for gid, g in games.items():
        o = odds_games.get(gid)
        if not o or not g.get("early") or g.get("status") != "pre": continue
        if g.get("pm") is not None and o.get("sp") is not None and not g.get("neutral"): sp.append(g["pm"] + o["sp"])
        if g.get("pt") is not None and o.get("tot") is not None: tt.append(g["pt"] - o["tot"])
    med = lambda a: 0.0 if len(a) < min_n else round(float(pd.Series(a).median()), 2)
    return dict(sp=med(sp), tot=med(tt), n=min(len(sp), len(tt)))

def calibrate_all(games, odds_games):
    """games with the early-season market calibration applied (pm, pt), plus the calibration itself"""
    cal = market_cal(games, odds_games); out = {}
    for gid, g in games.items():
        if not g.get("early") or g.get("pm") is None: out[gid] = g; continue
        out[gid] = dict(g, pm=g["pm"] if g.get("neutral") else g["pm"] - cal["sp"], pt=None if g.get("pt") is None else g["pt"] - cal["tot"],
                        cal=dict(sp=0.0 if g.get("neutral") else cal["sp"], tot=cal["tot"]))
    return out, cal


PRIME_MOVE = 2.5
def wild_gap(g, b, o):
    """early season: the model is more than 6 pts off the market's spread (10 on a total) - no PRIME then (same as the board)"""
    if not g.get("early"): return False
    if b["market"] == "total": return g.get("pt") is not None and o.get("tot") is not None and abs(g["pt"] - o["tot"]) > 10
    return g.get("pm") is not None and o.get("sp") is not None and abs(g["pm"] + o["sp"]) > 6
def is_prime(g, b, o):
    """PRIME: line expected to move 2.5+ pts against this price by tip-off (same as the board) - the bets ahead of the market.
    Not in early season when the model is far off the market (wild_gap)."""
    if wild_gap(g, b, o): return False
    tm = timing(g, b, o); return tm is not None and tm >= PRIME_MOVE

def caution(g, b, o):
    """CAUTION: a total where the model is also 4+ pts off the market's spread (those lost in testing); returns the gap or None"""
    if b["market"] != "total" or o.get("sp") is None or g.get("pm") is None: return None
    d = abs(g["pm"] + o["sp"]); return d if d >= 4 else None

ROAD_MIN = 0.06
def min_for(g, b, base):
    """minimum edge for a bet: road-team spread/moneyline bets (not at neutral sites) need 6% (same rule as the board)"""
    return max(base, ROAD_MIN) if b["market"] != "total" and not g.get("neutral") and b["side"] == "away" else base


# Model-led spreads only (Nov 24 2026): recommend a spread only where the model's lean beats the book's head start (lead). Live ledger,
# 203 graded spreads: model-led recs - market moved +0.79 pts our way on average (56% of recs; +1.40 / 63% once both teams had 5+
# games), book-led -0.49 (30%). Same as the board's MODEL_LED.
MODEL_LED = True
def top_bets(bets):
    """the best side bet (spread or moneyline) and the best total for a game - the board shows/alerts both"""
    s = next((b for b in bets if b["market"] != "total" and (not MODEL_LED or b.get("lead", True))), None); t = next((b for b in bets if b["market"] == "total"), None)
    return [b for b in (s, t) if b]


def arbs_for(o, books=None):
    """Arbs (both sides at two books sum to under 100%) and middles (a 1+ pt gap at <= 6% combined hold)."""
    opt, books = o.get("opt") or {}, books or []
    bk = lambda i: books[i] if i is not None and 0 <= i < len(books) else ""
    dec = lambda p: 1 + payout(p); out = []
    def pair(A, B, kind, gap, sa, sb):
        for a in A or []:
            for b in B or []:
                if a[2] == b[2]: continue          # [line, price, book index, (bet-slip link)]
                w = gap(a[0], b[0]); s = 1 / dec(a[1]) + 1 / dec(b[1])
                if w < -1e-9: continue
                if s < 1 - 1e-9 or (w >= 1 - 1e-9 and s <= 1.06):
                    out.append(dict(kind=kind, a=(sa, a[0], a[1], bk(a[2])), b=(sb, b[0], b[1], bk(b[2])), width=w, sum=s, arb=s < 1 - 1e-9))
    pair(opt.get("sh"), opt.get("sa"), "spread", lambda x, y: x + y, "home", "away")
    if "total" in MARKETS: pair(opt.get("un"), opt.get("ov"), "total", lambda u, v: u - v, "under", "over")
    if "ml" in MARKETS and opt.get("mh") and opt.get("ma"):
        pair([[0] + list(opt["mh"])], [[0] + list(opt["ma"])], "ml", lambda x, y: 0, "home", "away")
    return sorted(out, key=lambda x: (not x["arb"], x["sum"]))


CL = dict(m=0.601, mE=-0.239, c=-0.056, bm=0.529, bmE=-0.228, bb=0.107, bbE=-0.029, bc=-0.063, t=0.319, tc=0.292)
def timing(g, b, o):
    """(+pts) line expected to move against this price by close -> bet now; (-pts) expected to drift your way."""
    cap = lambda x, c: max(-c, min(c, x)); e = 1 if g.get("early") else 0
    if b["market"] == "spread":
        op = (o.get("open") or {}).get("sp", o.get("sp"))
        if op is None or o.get("sp") is None: return None
        dm = cap(-g["pm"] - op, 8)
        mv = ((CL["bm"] + CL["bmE"] * e) * dm + (CL["bb"] + CL["bbE"] * e) * cap(-o["bpi"] - op, 8) + CL["bc"]) if o.get("bpi") is not None \
             else (CL["m"] + CL["mE"] * e) * dm + CL["c"]
        left = op + mv - o["sp"]
        return -left if b["side"] == "home" else left
    if b["market"] == "total" and g.get("pt") is not None:
        ot = (o.get("open") or {}).get("tot", o.get("tot"))
        if ot is None or o.get("tot") is None: return None
        left = ot + CL["t"] * cap(g["pt"] - ot, 12) + CL["tc"] - o["tot"]
        return left if b["side"] == "over" else -left
    return None

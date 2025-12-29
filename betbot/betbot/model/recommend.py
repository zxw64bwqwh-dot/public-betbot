import sqlite3
from math import erf, sqrt

def normal_cdf(x, mu, sigma):
    return 0.5 * (1.0 + erf((x - mu) / (sigma * sqrt(2.0))))

def model_total_probs(line, mu, sigma=13.5):
    # P(Total > line) assuming Normal(mu, sigma)
    p_over = 1.0 - normal_cdf(line, mu, sigma)
    return p_over, (1.0 - p_over)

from pathlib import Path
from math import floor
from collections import defaultdict

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

BANKROLL = 20.0
MAX_PER_BET = 4.0
MAX_PER_SLATE = 10.0
BET_INCREMENT = 0.50

# Aggressive fractional Kelly (we'll tune later)
KELLY_FRACTION = 0.50

def american_to_decimal(a: int) -> float:
    if a > 0:
        return 1.0 + (a / 100.0)
    return 1.0 + (100.0 / abs(a))

def implied_prob_from_decimal(d: float) -> float:
    return 1.0 / d

def no_vig_two_way(p1: float, p2: float):
    s = p1 + p2
    return (p1 / s, p2 / s) if s > 0 else (None, None)

def round_down_to_increment(x: float, inc: float) -> float:
    return floor(x / inc) * inc

def kelly_stake(bankroll: float, p: float, dec_odds: float) -> float:
    # Kelly fraction for decimal odds:
    # f* = (bp - q)/b where b=dec-1, q=1-p
    b = dec_odds - 1.0
    q = 1.0 - p
    f = (b * p - q) / b if b > 0 else 0.0
    if f <= 0:
        return 0.0
    stake = bankroll * (f * KELLY_FRACTION)
    return stake

def latest_snapshot_ts(conn):
    return conn.execute(
        "select max(ts_utc) from odds_snapshots where book='draftkings'"
    ).fetchone()[0]

def load_latest_two_way_markets(conn, ts):
    rows = conn.execute(
        """
        select game_id, market_type, selection, line, american_odds
        from odds_snapshots
        where book='draftkings' and ts_utc=? and market_type in ('spread','total')
        """,
        (ts,),
    ).fetchall()

    g = defaultdict(list)
    for game_id, market_type, selection, line, american in rows:
        g[(game_id, market_type, line)].append((selection, int(american)))
    return g

def get_user_prob(game_id, market_type, line, selection) -> float:
    """
    TEMP: manual probability input. Later this will call your trained model.
    Input is a float like 0.54.
    """
    prompt = f"Enter your model prob for {game_id} {market_type} line={line} pick={selection} (0-1, blank=skip): "
    s = input(prompt).strip()
    if not s:
        return None
    try:
        p = float(s)
        if p <= 0 or p >= 1:
            return None
        return p
    except:
        return None

def main():
    conn = sqlite3.connect(DB_PATH)
    ts = latest_snapshot_ts(conn)
    if not ts:
        print("No DraftKings snapshots found.")
        return

    markets = load_latest_two_way_markets(conn, ts)

    recommendations = []
    slate_staked = 0.0

    print(f"Snapshot: {ts}")
    print("Manual-prob recommend mode (temporary). Leave blank to skip a bet.")
    print("-" * 80)

    for (game_id, market_type, line), outs in sorted(markets.items()):
        if len(outs) != 2:
            continue

        # compute no-vig fair probs for reference
        decs = [(sel, american_to_decimal(a), a) for sel, a in outs]
        p_raw = [implied_prob_from_decimal(d) for _, d, _ in decs]
        f1, f2 = no_vig_two_way(p_raw[0], p_raw[1])

        # ask for user/model prob for each side; pick best EV if any
        best = None
        for idx, (sel, dec, a) in enumerate(decs):
          p_over, p_under = model_total_probs(line, mu=line)

p_model = p_over if sel == "over" else p_under

            if p_model is None:
                continue
            ev = (p_model * dec) - 1.0   # expected ROI per $1
            if best is None or ev > best["ev"]:
                best = {
                    "game_id": game_id,
                    "market_type": market_type,
                    "line": line,
                    "selection": sel,
                    "american": a,
                    "decimal": dec,
                    "p_model": p_model,
                    "fair_prob": (f1 if idx == 0 else f2),
                    "ev": ev,
                }

        if not best:
            continue

        # stake sizing
        stake = kelly_stake(BANKROLL, best["p_model"], best["decimal"])
        stake = min(stake, MAX_PER_BET, max(0.0, MAX_PER_SLATE - slate_staked))
        stake = round_down_to_increment(stake, BET_INCREMENT)

        if stake <= 0:
            continue

        best["stake"] = stake
        slate_staked += stake
        recommendations.append(best)

        if slate_staked >= MAX_PER_SLATE:
            break

    conn.close()

    if not recommendations:
        print("No bets qualified (positive Kelly stake after caps).")
        return

    print("\nRECOMMENDATIONS")
    print("=" * 80)
    for r in sorted(recommendations, key=lambda x: x["ev"], reverse=True):
        print(
            f"{r['game_id']} | {r['market_type']} line={r['line']} | {r['selection']} {r['american']:+} "
            f"| p={r['p_model']:.3f} (fair~{r['fair_prob']:.3f}) | EV={r['ev']*100:.2f}% | STAKE=${r['stake']:.2f}"
        )
    print(f"\nTotal staked this slate: ${sum(r['stake'] for r in recommendations):.2f} / ${MAX_PER_SLATE:.2f}")

if __name__ == "__main__":
    main()

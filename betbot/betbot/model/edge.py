import sqlite3
from pathlib import Path
from math import isfinite

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

def american_to_implied_prob(a: int) -> float:
    # returns implied prob including vig (raw)
    if a > 0:
        return 100.0 / (a + 100.0)
    return (-a) / ((-a) + 100.0)

def no_vig_two_way(p1: float, p2: float):
    s = p1 + p2
    if s <= 0:
        return None, None
    return p1 / s, p2 / s

def latest_snapshot_ts(conn):
    row = conn.execute("select max(ts_utc) from odds_snapshots where book='draftkings'").fetchone()
    return row[0]

def main():
    conn = sqlite3.connect(DB_PATH)
    ts = latest_snapshot_ts(conn)
    if not ts:
        print("No DraftKings snapshots found.")
        return

    # Pull latest DK rows for spreads/totals for that snapshot
    rows = conn.execute(
        """
        select game_id, market_type, selection, line, american_odds
        from odds_snapshots
        where book='draftkings' and ts_utc=? and market_type in ('spread','total')
        """,
        (ts,),
    ).fetchall()

    # Group into two-way markets (game_id, market_type, line)
    from collections import defaultdict
    g = defaultdict(list)
    for game_id, market_type, selection, line, american in rows:
        g[(game_id, market_type, line)].append((selection, int(american)))

    print(f"Snapshot: {ts}")
    print("Market (no-vig fair probs) — this is your baseline for EV/edge")
    print("-" * 70)

    for (game_id, market_type, line), outs in sorted(g.items()):
        if len(outs) != 2:
            continue

        (sel1, a1), (sel2, a2) = outs[0], outs[1]
        p1 = american_to_implied_prob(a1)
        p2 = american_to_implied_prob(a2)
        f1, f2 = no_vig_two_way(p1, p2)

        if not (isfinite(f1) and isfinite(f2)):
            continue

        print(f"{game_id} | {market_type:6} | line={line} | {sel1} {a1:+} fair={f1:.3f} | {sel2} {a2:+} fair={f2:.3f}")

    conn.close()

if __name__ == "__main__":
    main()

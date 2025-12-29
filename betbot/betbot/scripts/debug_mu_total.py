import argparse
import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def league_avg_total(conn: sqlite3.Connection, lookback_days: int = 365) -> float:
    row = conn.execute("""
        SELECT AVG(total_score) AS avg_total
        FROM scores
        WHERE completed=1
          AND updated_utc >= datetime('now', ?)
          AND total_score IS NOT NULL
    """, (f"-{lookback_days} days",)).fetchone()
    return float(row[0]) if row and row[0] is not None else 45.0


def team_avgs(conn: sqlite3.Connection, lookback_days: int = 365):
    rows = conn.execute("""
        SELECT
          g.home_team, g.away_team,
          s.home_score, s.away_score
        FROM scores s
        JOIN games g ON g.game_id = s.game_id
        WHERE s.completed=1
          AND s.updated_utc >= datetime('now', ?)
          AND s.home_score IS NOT NULL
          AND s.away_score IS NOT NULL
    """, (f"-{lookback_days} days",)).fetchall()

    agg = {}
    def ensure(t):
        if t not in agg:
            agg[t] = {"pf_sum": 0.0, "pa_sum": 0.0, "n": 0}

    for home, away, hs, aws in rows:
        if not home or not away:
            continue
        ensure(home); ensure(away)
        hs = float(hs); aws = float(aws)

        agg[home]["pf_sum"] += hs
        agg[home]["pa_sum"] += aws
        agg[home]["n"] += 1

        agg[away]["pf_sum"] += aws
        agg[away]["pa_sum"] += hs
        agg[away]["n"] += 1

    # finalize averages
    out = {}
    for t, v in agg.items():
        n = v["n"]
        out[t] = {
            "n": n,
            "pf": (v["pf_sum"] / n) if n else None,
            "pa": (v["pa_sum"] / n) if n else None,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-id", required=True)
    ap.add_argument("--min-games", type=int, default=4)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    g = conn.execute("""
        SELECT home_team, away_team, kickoff_utc
        FROM games
        WHERE game_id=?
    """, (args.game_id,)).fetchone()

    if not g:
        print("Game not found in games table.")
        return 0

    league = league_avg_total(conn, 365)
    stats = team_avgs(conn, 365)

    home = g["home_team"]
    away = g["away_team"]

    print(f"game_id: {args.game_id}")
    print(f"kickoff_utc: {g['kickoff_utc']}")
    print(f"matchup: {away} @ {home}")
    print(f"league_avg_total (365d): {league:.2f}")

    hs = stats.get(home)
    a = stats.get(away)

    print("\nteam stats (365d from completed scores):")
    print(f"HOME {home}: {hs}")
    print(f"AWAY {away}: {a}")

    if not hs or not a or hs["n"] < args.min_games or a["n"] < args.min_games:
        print(f"\nProjection fallback: using league average total (min_games={args.min_games}).")
        mu = league
    else:
        home_points = (hs["pf"] + a["pa"]) / 2.0
        away_points = (a["pf"] + hs["pa"]) / 2.0
        mu = home_points + away_points
        print(f"\nProjected home points: {home_points:.2f}")
        print(f"Projected away points: {away_points:.2f}")

    print(f"\nmu_total: {mu:.2f}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

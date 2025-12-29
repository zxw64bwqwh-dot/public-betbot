import argparse
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def p_win_total(selection: str, line: float, mu: float, sigma: float) -> float:
    if sigma <= 0:
        return 0.5
    z = (line - mu) / sigma
    p_under = norm_cdf(z)
    sel = (selection or "").strip().lower()
    if sel == "under":
        return p_under
    if sel == "over":
        return 1.0 - p_under
    return 0.5


def ev_from_american(p_win: float, american_odds: int) -> float:
    if american_odds >= 0:
        profit = american_odds / 100.0
    else:
        profit = 100.0 / abs(american_odds)
    return p_win * profit - (1.0 - p_win)


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS candidates_totals (
            cand_id INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_utc TEXT NOT NULL,
            model_version TEXT NOT NULL,
            game_id TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            book TEXT NOT NULL,
            selection TEXT NOT NULL,
            line REAL NOT NULL,
            american_odds INTEGER NOT NULL,
            ts_utc TEXT NOT NULL,
            mu REAL NOT NULL,
            sigma REAL NOT NULL,
            p_win REAL NOT NULL,
            ev REAL NOT NULL
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS ix_candidates_totals_mv_time
        ON candidates_totals(model_version, captured_utc)
    """)


def league_avg_total(conn: sqlite3.Connection, lookback_days: int = 365) -> float:
    row = conn.execute("""
        SELECT AVG(total_score) AS avg_total
        FROM scores
        WHERE completed=1
          AND updated_utc >= datetime('now', ?)
          AND total_score IS NOT NULL
    """, (f"-{lookback_days} days",)).fetchone()
    if row and row[0] is not None:
        return float(row[0])
    return 45.0


def team_avgs(conn: sqlite3.Connection, lookback_days: int = 365) -> dict[str, dict[str, float]]:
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

    agg: dict[str, dict[str, float]] = {}
    def ensure(t: str) -> None:
        if t not in agg:
            agg[t] = {"pf": 0.0, "pa": 0.0, "n": 0.0}

    for home, away, hs, aws in rows:
        if not home or not away:
            continue
        ensure(home); ensure(away)
        hs = float(hs); aws = float(aws)

        agg[home]["pf"] += hs
        agg[home]["pa"] += aws
        agg[home]["n"] += 1.0

        agg[away]["pf"] += aws
        agg[away]["pa"] += hs
        agg[away]["n"] += 1.0

    for t, v in agg.items():
        n = v["n"]
        if n > 0:
            v["pf"] /= n
            v["pa"] /= n
    return agg


def project_mu_total(conn: sqlite3.Connection, game_id: str, team_stats: dict, league_total: float, min_games: int = 4) -> float:
    row = conn.execute("""
        SELECT home_team, away_team
        FROM games
        WHERE game_id=?
    """, (game_id,)).fetchone()
    if not row or not row[0] or not row[1]:
        return league_total

    home, away = row[0], row[1]
    hs = team_stats.get(home)
    as_ = team_stats.get(away)
    if not hs or not as_:
        return league_total
    if int(hs["n"]) < min_games or int(as_["n"]) < min_games:
        return league_total

    home_points = (hs["pf"] + as_["pa"]) / 2.0
    away_points = (as_["pf"] + hs["pa"]) / 2.0
    return float(home_points + away_points)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", default="totals_v2_best_execution")
    ap.add_argument("--sigma", type=float, default=10.70)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--min-ev", type=float, default=-1.0)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    ensure_table(conn)

    captured = now_utc_iso()
    league_total = league_avg_total(conn, 365)
    stats = team_avgs(conn, 365)

    rows = conn.execute("""
        WITH future_games AS (
            SELECT game_id, kickoff_utc
            FROM games
            WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
        ),
        latest AS (
            SELECT
                o.game_id, o.book, o.selection,
                MAX(datetime(replace(o.ts_utc,'Z','+00:00'))) AS max_ts
            FROM odds_snapshots o
            JOIN future_games g ON g.game_id=o.game_id
            WHERE o.market_type='total'
              AND o.selection IN ('over','under')
            GROUP BY o.game_id, o.book, o.selection
        )
        SELECT
            g.game_id, g.kickoff_utc,
            o.book, o.selection, o.line, o.american_odds, o.ts_utc
        FROM latest l
        JOIN odds_snapshots o
          ON o.game_id=l.game_id AND o.book=l.book AND o.selection=l.selection
         AND datetime(replace(o.ts_utc,'Z','+00:00'))=l.max_ts
        JOIN future_games g ON g.game_id=l.game_id
    """).fetchall()

    cands = []
    for r in rows:
        if r["line"] is None or r["american_odds"] is None:
            continue
        line = float(r["line"])
        odds = int(r["american_odds"])

        mu = project_mu_total(conn, r["game_id"], stats, league_total, min_games=4)
        sigma = float(args.sigma)

        p = p_win_total(r["selection"], line, mu, sigma)
        ev = ev_from_american(p, odds)
        cands.append((ev, r, mu, sigma, p))

    cands.sort(key=lambda x: x[0], reverse=True)
    selected = [c for c in cands if c[0] >= args.min_ev][: max(1, args.top)]

    ins = 0
    for ev, r, mu, sigma, p in selected:
        conn.execute("""
            INSERT INTO candidates_totals (
                captured_utc, model_version, game_id, kickoff_utc, book, selection,
                line, american_odds, ts_utc, mu, sigma, p_win, ev
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            captured, args.model_version,
            r["game_id"], r["kickoff_utc"], r["book"], r["selection"],
            float(r["line"]), int(r["american_odds"]), r["ts_utc"],
            float(mu), float(sigma), float(p), float(ev)
        ))
        ins += 1

    conn.commit()
    conn.close()
    print(f"Captured {ins} totals candidates at {captured} (top={args.top}, min_ev={args.min_ev}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")
MODEL_VERSION = "totals_v2_best_execution"


@dataclass
class Candidate:
    created_utc: str
    game_id: str
    kickoff_utc: str
    book: str
    market_type: str
    selection: str
    line: float
    american_odds: int
    snapshot_ts_utc: str
    mu: float
    sigma: float
    p_win: float
    ev: float
    has_history: bool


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


def ensure_dedupe_index(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_picks_execution_dedupe
        ON picks(model_version, game_id, book, market_type, selection, line, american_odds)
    """)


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

    out: dict[str, dict[str, float]] = {}
    for t, v in agg.items():
        n = v["n"]
        out[t] = {
            "n": float(n),
            "pf": (v["pf_sum"] / n) if n else None,
            "pa": (v["pa_sum"] / n) if n else None,
        }
    return out


def project_mu_total(conn: sqlite3.Connection, game_id: str, stats: dict, min_games: int) -> tuple[float, bool]:
    row = conn.execute("""
        SELECT home_team, away_team
        FROM games
        WHERE game_id=?
    """, (game_id,)).fetchone()

    if not row or not row[0] or not row[1]:
        return (0.0, False)

    home, away = row[0], row[1]
    hs = stats.get(home)
    a = stats.get(away)

    if not hs or not a:
        return (0.0, False)

    if int(hs["n"]) < min_games or int(a["n"]) < min_games:
        return (0.0, False)

    home_points = (float(hs["pf"]) + float(a["pa"])) / 2.0
    away_points = (float(a["pf"]) + float(hs["pa"])) / 2.0
    return (float(home_points + away_points), True)


def fetch_latest_totals_future_games(conn: sqlite3.Connection, sigma: float, min_games: int) -> list[Candidate]:
    created = now_utc_iso()
    stats = team_avgs(conn, lookback_days=365)

    rows = conn.execute("""
        WITH future_games AS (
            SELECT game_id, kickoff_utc
            FROM games
            WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
        ),
        latest AS (
            SELECT
                o.game_id, o.book, o.market_type, o.selection,
                MAX(datetime(replace(o.ts_utc,'Z','+00:00'))) AS max_ts
            FROM odds_snapshots o
            JOIN future_games g ON g.game_id=o.game_id
            WHERE o.market_type='total'
              AND o.selection IN ('over','under')
            GROUP BY o.game_id, o.book, o.market_type, o.selection
        )
        SELECT
            g.game_id,
            g.kickoff_utc,
            o.book,
            o.market_type,
            o.selection,
            o.line,
            o.american_odds,
            o.ts_utc
        FROM latest l
        JOIN odds_snapshots o
          ON o.game_id = l.game_id
         AND o.book = l.book
         AND o.market_type = l.market_type
         AND o.selection = l.selection
         AND datetime(replace(o.ts_utc,'Z','+00:00')) = l.max_ts
        JOIN future_games g
          ON g.game_id = l.game_id
    """).fetchall()

    out: list[Candidate] = []
    for (game_id, kickoff_utc, book, market_type, selection, line, american_odds, ts_utc) in rows:
        if line is None or american_odds is None:
            continue

        line_f = float(line)
        odds_i = int(american_odds)

        mu, ok = project_mu_total(conn, game_id, stats, min_games=min_games)

        # Safety: if no history, force EV low so we never "bet" garbage.
        if not ok:
            p = 0.0
            ev = -999.0
            mu_display = float("nan")
        else:
            p = p_win_total(selection, line_f, mu, sigma)
            ev = ev_from_american(p, odds_i)
            mu_display = mu

        out.append(Candidate(
            created_utc=created,
            game_id=game_id,
            kickoff_utc=kickoff_utc,
            book=book,
            market_type=market_type,
            selection=selection,
            line=line_f,
            american_odds=odds_i,
            snapshot_ts_utc=ts_utc,
            mu=mu_display,
            sigma=sigma,
            p_win=p,
            ev=ev,
            has_history=ok,
        ))
    return out


def insert_pick(conn: sqlite3.Connection, c: Candidate) -> int:
    cur = conn.cursor()
    cur.execute("""
        INSERT OR IGNORE INTO picks (
            created_utc, game_id, kickoff_utc, book, market_type, selection,
            line, american_odds, snapshot_ts_utc,
            mu, sigma, p_win, ev, model_version
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        c.created_utc, c.game_id, c.kickoff_utc, c.book, c.market_type, c.selection,
        c.line, c.american_odds, c.snapshot_ts_utc,
        c.mu, c.sigma, c.p_win, c.ev, MODEL_VERSION
    ))
    return cur.rowcount


def print_pick(conn: sqlite3.Connection, c: Candidate) -> None:
    row = conn.execute("SELECT home_team, away_team FROM games WHERE game_id=?", (c.game_id,)).fetchone()
    matchup = ""
    if row and row[0] and row[1]:
        matchup = f"{row[1]} @ {row[0]}"
    print(f"\n{c.kickoff_utc}  {matchup}  [{c.book}]")
    print(f"  Line {c.line:.1f}  Pick: {c.selection.upper()}  Odds: {c.american_odds:+d}")
    print(f"  mu={c.mu} sigma={c.sigma:.2f}  P(win)={c.p_win:.3f}  EV={c.ev:.3f}")
    print(f"  snapshot={c.snapshot_ts_utc}")
    if not c.has_history:
        print("  NOTE: skipped for execution (insufficient team history).")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-ev", type=float, default=0.02)
    ap.add_argument("--sigma", type=float, default=10.70)
    ap.add_argument("--limit", type=int, default=1)
    ap.add_argument("--min-games", type=int, default=4)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    ensure_dedupe_index(conn)

    print(f"Model version: {MODEL_VERSION}")
    print(f"min_ev={args.min_ev}  min_games={args.min_games}")

    candidates = fetch_latest_totals_future_games(conn, args.sigma, args.min_games)
    if not candidates:
        print("\nNo candidates found for future games.")
        conn.close()
        return 0

    # Only allow executions with history and ev threshold
    eligible = [c for c in candidates if c.has_history and c.ev >= args.min_ev]
    eligible.sort(key=lambda x: x.ev, reverse=True)

    if not eligible:
        print("\nNo eligible picks.")
        conn.close()
        return 0

    inserted = 0
    for c in eligible[: max(1, args.limit)]:
        print_pick(conn, c)
        inserted += insert_pick(conn, c)

    conn.commit()
    print(f"\nInserted {inserted} new picks (duplicates ignored).")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

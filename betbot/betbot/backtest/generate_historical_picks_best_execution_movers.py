import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import math

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

DEFAULT_SIGMA = 14.0
DEFAULT_BIAS = 0.0


def american_to_decimal(american: int) -> float:
    if american > 0:
        return 1.0 + american / 100.0
    return 1.0 + 100.0 / abs(american)


def expected_value(p_win: float, american: int) -> float:
    dec = american_to_decimal(american)
    return p_win * (dec - 1.0) - (1.0 - p_win)


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def prob_over(line: float, mu: float, sigma: float) -> float:
    z = (line - mu) / sigma
    return 1.0 - normal_cdf(z)


def prob_under(line: float, mu: float, sigma: float) -> float:
    return 1.0 - prob_over(line, mu, sigma)


def load_param(conn, key: str, default: float) -> float:
    row = conn.execute("SELECT value FROM model_params WHERE key=?", (key,)).fetchone()
    if not row or row[0] is None:
        return default
    return float(row[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=30)
    ap.add_argument("--bet-lag-mins", type=int, default=60)
    ap.add_argument("--min-ev", type=float, default=0.02)
    ap.add_argument("--move-min", type=float, default=0.5)
    ap.add_argument("--model-version", required=True)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)

    bias_global = load_param(conn, "bias_total", DEFAULT_BIAS)
    sigma_global = load_param(conn, "sigma_total", DEFAULT_SIGMA)

    created = datetime.now(timezone.utc).isoformat()
    inserted = 0

    # Only consider games that are completed (have scores.completed=1) so backtest can grade immediately.
    # Use bet-time snapshot: latest snapshot <= kickoff - bet_lag.
    # Apply movement filter: within all snapshots before kickoff, max(line)-min(line) >= move_min (per book).
    rows = conn.execute("""
        WITH completed_games AS (
          SELECT g.game_id, g.kickoff_utc, g.home_team, g.away_team
          FROM games g
          JOIN scores s ON s.game_id = g.game_id
          WHERE s.completed=1
            AND datetime(g.kickoff_utc) >= datetime('now', ?)
            AND datetime(g.kickoff_utc) <= datetime('now')
        ),
        movement AS (
          SELECT
            o.game_id,
            o.book,
            (MAX(o.line) - MIN(o.line)) AS move
          FROM odds_snapshots o
          JOIN completed_games cg ON cg.game_id = o.game_id
          WHERE o.market_type='total'
            AND o.selection='over'
            AND datetime(o.ts_utc) <= datetime(cg.kickoff_utc)
          GROUP BY o.game_id, o.book
        ),
        snaps AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            o.line,
            o.american_odds,
            o.ts_utc,
            cg.kickoff_utc,
            cg.home_team,
            cg.away_team
          FROM odds_snapshots o
          JOIN completed_games cg ON cg.game_id = o.game_id
          JOIN movement m ON m.game_id=o.game_id AND m.book=o.book
          WHERE o.market_type='total'
            AND o.selection IN ('over','under')
            AND m.move >= ?
            AND datetime(o.ts_utc) <= datetime(cg.kickoff_utc, ?)
        ),
        latest AS (
          SELECT
            game_id,
            book,
            selection,
            MAX(datetime(ts_utc)) AS ts_utc
          FROM snaps
          GROUP BY game_id, book, selection
        )
        SELECT
          s.game_id,
          s.book,
          s.selection,
          s.line,
          s.american_odds,
          s.ts_utc,
          s.kickoff_utc,
          s.home_team,
          s.away_team
        FROM snaps s
        JOIN latest l
          ON s.game_id=l.game_id
         AND s.book=l.book
         AND s.selection=l.selection
         AND datetime(s.ts_utc)=l.ts_utc
        ORDER BY s.game_id, s.book
    """, (f"-{args.days_back} days", float(args.move_min), f"-{args.bet_lag_mins} minutes")).fetchall()

    by_game_book = {}
    for game_id, book, sel, line, odds, ts, kickoff, home, away in rows:
        key = (game_id, book)
        by_game_book.setdefault(key, {
            "game_id": game_id,
            "book": book,
            "kickoff": kickoff,
            "matchup": f"{away} @ {home}",
            "ts": ts,
            "over": None,
            "under": None
        })
        by_game_book[key][sel] = {"line": float(line), "odds": int(odds)}
        by_game_book[key]["ts"] = ts

    best_per_game = {}

    for (game_id, book), g in by_game_book.items():
        if not g["over"] or not g["under"]:
            continue

        bias = load_param(conn, f"bias_total__{book}", bias_global)
        sigma = load_param(conn, f"sigma_total__{book}", sigma_global)

        line = g["over"]["line"]
        mu = line + bias

        p_over = prob_over(line, mu, sigma)
        p_under = prob_under(line, mu, sigma)

        ev_over = expected_value(p_over, g["over"]["odds"])
        ev_under = expected_value(p_under, g["under"]["odds"])

        if ev_over >= ev_under:
            sel = "over"
            odds = g["over"]["odds"]
            pwin = p_over
            ev = ev_over
        else:
            sel = "under"
            odds = g["under"]["odds"]
            pwin = p_under
            ev = ev_under

        if ev < float(args.min_ev):
            continue

        cand = {
            "game_id": g["game_id"],
            "kickoff": g["kickoff"],
            "matchup": g["matchup"],
            "book": book,
            "selection": sel,
            "line": line,
            "odds": odds,
            "ts": g["ts"],
            "mu": mu,
            "sigma": sigma,
            "pwin": pwin,
            "ev": ev
        }

        prev = best_per_game.get(game_id)
        if prev is None or cand["ev"] > prev["ev"]:
            best_per_game[game_id] = cand

    for p in best_per_game.values():
        cur = conn.execute("""
            INSERT OR IGNORE INTO picks (
              created_utc, game_id, kickoff_utc, book,
              market_type, selection, line, american_odds, snapshot_ts_utc,
              mu, sigma, p_win, ev, model_version
            ) VALUES (
              ?, ?, ?, ?,
              'total', ?, ?, ?, ?,
              ?, ?, ?, ?, ?
            )
        """, (
            created,
            p["game_id"],
            p["kickoff"],
            p["book"],
            p["selection"],
            p["line"],
            p["odds"],
            p["ts"],
            p["mu"],
            p["sigma"],
            p["pwin"],
            p["ev"],
            args.model_version
        ))
        inserted += cur.rowcount

    conn.commit()
    conn.close()

    print(f"Inserted {inserted} historical picks.")
    print(f"Model version: {args.model_version}")
    print(f"Filter: move_min>={args.move_min}, bet_lag_mins={args.bet_lag_mins}, min_ev>={args.min_ev}, days_back={args.days_back}")


if __name__ == "__main__":
    main()

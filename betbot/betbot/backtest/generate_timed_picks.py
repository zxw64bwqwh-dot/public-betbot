import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # C:\betbot\betbot
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from model.probability import prob_over, prob_under, expected_value

PROJECT_ROOT = BASE_DIR.parents[0]  # C:\betbot
DB_PATH = PROJECT_ROOT / "data" / "betbot.sqlite"

DEFAULT_SIGMA_TOTAL = 14.0
DEFAULT_BIAS_TOTAL = 0.0

CLOSING_LAG_SECONDS = 300  # 5 minutes


def load_param(conn, key: str, default: float) -> float:
    row = conn.execute("SELECT value FROM model_params WHERE key = ?", (key,)).fetchone()
    if row is None or row[0] is None:
        return default
    try:
        return float(row[0])
    except Exception:
        return default


def ensure_tables(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS picks (
            pick_id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_utc TEXT NOT NULL,

            game_id TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            book TEXT NOT NULL,

            market_type TEXT NOT NULL,
            selection TEXT NOT NULL,
            line REAL NOT NULL,
            american_odds INTEGER NOT NULL,
            snapshot_ts_utc TEXT NOT NULL,

            mu REAL NOT NULL,
            sigma REAL NOT NULL,
            p_win REAL NOT NULL,
            ev REAL NOT NULL,

            model_version TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_picks_unique
        ON picks (game_id, book, market_type, selection, line, american_odds, snapshot_ts_utc, model_version)
    """)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=30)
    ap.add_argument("--bet-lag-mins", type=int, default=120, help="Bet time = kickoff - bet_lag_mins")
    ap.add_argument("--min-ev", type=float, default=-1.0, help="Insert all by default (even negative EV).")
    ap.add_argument("--model-version", type=str, default=None)
    args = ap.parse_args()

    model_version = args.model_version or f"hist_totals_timed_Tminus{args.bet_lag_mins}m"

    conn = sqlite3.connect(DB_PATH)
    ensure_tables(conn)

    # book-specific, fallback to global, fallback to defaults
    bias_global = load_param(conn, "bias_total", DEFAULT_BIAS_TOTAL)
    sigma_global = load_param(conn, "sigma_total", DEFAULT_SIGMA_TOTAL)

    bet_lag_seconds = int(args.bet_lag_mins) * 60

    rows = conn.execute(
        f"""
        WITH bet_snap AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            MAX(datetime(o.ts_utc)) AS max_ts
          FROM odds_snapshots o
          JOIN games g ON g.game_id = o.game_id
          WHERE o.market_type='total'
            AND o.selection IN ('over','under')
            AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, '-' || {bet_lag_seconds} || ' seconds')
          GROUP BY o.game_id, o.book, o.selection
        )
        SELECT
          g.game_id,
          g.kickoff_utc,
          g.home_team,
          g.away_team,
          b.book,
          b.selection,
          o.line,
          o.american_odds,
          o.ts_utc
        FROM games g
        JOIN scores s ON s.game_id = g.game_id AND s.completed = 1
        JOIN bet_snap b ON b.game_id = g.game_id
        JOIN odds_snapshots o
          ON o.game_id=b.game_id
         AND o.book=b.book
         AND o.selection=b.selection
         AND o.market_type='total'
         AND datetime(o.ts_utc)=b.max_ts
        WHERE datetime(g.kickoff_utc) >= datetime('now', ?)
        ORDER BY datetime(g.kickoff_utc) ASC, b.book ASC
        """,
        (f"-{args.days_back} days",),
    ).fetchall()

    if not rows:
        print("No completed games with eligible bet-time snapshots found.")
        print("You likely need more frequent odds snapshots or a smaller --bet-lag-mins.")
        conn.close()
        return

    grouped = {}
    for game_id, kickoff_utc, home, away, book, sel, line, amer, ts_utc in rows:
        key = (game_id, book)
        grouped.setdefault(key, {
            "game_id": game_id,
            "kickoff_utc": kickoff_utc,
            "matchup": f"{away} @ {home}",
            "book": book,
            "over": None,
            "under": None,
        })
        grouped[key][sel] = {"line": float(line), "american_odds": int(amer), "ts_utc": ts_utc}

    inserted = 0
    considered = 0
    created = datetime.now(timezone.utc).isoformat()

    for (_gid, _book), g in grouped.items():
        if g["over"] is None or g["under"] is None:
            continue

        considered += 1

        book = g["book"]
        bias = load_param(conn, f"bias_total__{book}", bias_global)
        sigma = load_param(conn, f"sigma_total__{book}", sigma_global)

        # Use bet-time line (we assume same total line for both sides; take over)
        line = g["over"]["line"]
        mu = line + bias

        p_over = prob_over(line, mu, sigma)
        p_under = prob_under(line, mu, sigma)

        ev_over = expected_value(p_over, g["over"]["american_odds"])
        ev_under = expected_value(p_under, g["under"]["american_odds"])

        if ev_over >= ev_under:
            sel = "over"
            pick = g["over"]
            pwin = p_over
            ev = ev_over
        else:
            sel = "under"
            pick = g["under"]
            pwin = p_under
            ev = ev_under

        if ev < args.min_ev:
            continue

        cur = conn.execute(
            """
            INSERT OR IGNORE INTO picks (
              created_utc, game_id, kickoff_utc, book,
              market_type, selection, line, american_odds, snapshot_ts_utc,
              mu, sigma, p_win, ev, model_version
            ) VALUES (
              ?, ?, ?, ?,
              'total', ?, ?, ?, ?,
              ?, ?, ?, ?, ?
            )
            """,
            (
                created,
                g["game_id"],
                g["kickoff_utc"],
                g["book"],
                sel,
                pick["line"],
                pick["american_odds"],
                pick["ts_utc"],
                mu,
                sigma,
                pwin,
                ev,
                model_version,
            ),
        )
        inserted += cur.rowcount

    conn.commit()
    conn.close()

    print(f"Bet timing: kickoff - {args.bet_lag_mins} minutes")
    print(f"Using global bias_total={bias_global:.3f}, sigma_total={sigma_global:.3f}")
    print(f"Considered (game,book) pairs: {considered}")
    print(f"Inserted {inserted} timed historical picks (duplicates ignored).")
    print(f"Model version: {model_version}")


if __name__ == "__main__":
    main()

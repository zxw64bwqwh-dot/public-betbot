import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # C:\betbot\betbot
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from model.probability import (
    prob_over,
    prob_under,
    expected_value,
    implied_prob_from_american,
    devig_two_way,
)

PROJECT_ROOT = BASE_DIR.parents[0]  # C:\betbot
DB_PATH = PROJECT_ROOT / "data" / "betbot.sqlite"

DEFAULT_SIGMA_TOTAL = 14.0
DEFAULT_BIAS_TOTAL = 0.0

CLOSING_LAG_SECONDS = 300
MODEL_VERSION_DEFAULT = "hist_totals_v1_devig_closing_snapshot"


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
        CREATE TABLE IF NOT EXISTS model_params (
            key TEXT PRIMARY KEY,
            value REAL,
            updated_utc TEXT
        )
    """)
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
    ap.add_argument("--min-ev", type=float, default=-1.0)
    ap.add_argument("--model-version", type=str, default=MODEL_VERSION_DEFAULT)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    ensure_tables(conn)

    bias_total = load_param(conn, "bias_total", DEFAULT_BIAS_TOTAL)
    sigma_total = load_param(conn, "sigma_total", DEFAULT_SIGMA_TOTAL)

    rows = conn.execute(
        f"""
        WITH closing AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            MAX(datetime(o.ts_utc)) AS max_ts
          FROM odds_snapshots o
          JOIN games g ON g.game_id = o.game_id
          WHERE o.market_type = 'total'
            AND o.selection IN ('over','under')
            AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, '-' || {CLOSING_LAG_SECONDS} || ' seconds')
          GROUP BY o.game_id, o.book, o.selection
        )
        SELECT
          g.game_id,
          g.kickoff_utc,
          c.book,
          c.selection,
          o.line,
          o.american_odds,
          o.ts_utc
        FROM games g
        JOIN scores s ON s.game_id = g.game_id AND s.completed = 1
        JOIN closing c ON c.game_id = g.game_id
        JOIN odds_snapshots o
          ON o.game_id = c.game_id
         AND o.book = c.book
         AND o.selection = c.selection
         AND datetime(o.ts_utc) = c.max_ts
        WHERE datetime(g.kickoff_utc) >= datetime('now', ?)
        ORDER BY datetime(g.kickoff_utc) ASC, c.book ASC
        """,
        (f"-{args.days_back} days",),
    ).fetchall()

    if not rows:
        print("No completed games with closing total snapshots found.")
        conn.close()
        return

    grouped = {}
    for game_id, kickoff_utc, book, sel, line, amer, ts_utc in rows:
        key = (game_id, book)
        grouped.setdefault(key, {"game_id": game_id, "kickoff_utc": kickoff_utc, "book": book, "over": None, "under": None})
        grouped[key][sel] = {"line": float(line), "american_odds": int(amer), "ts_utc": ts_utc}

    created = datetime.now(timezone.utc).isoformat()
    inserted = 0
    considered = 0

    for (_gid, _book), g in grouped.items():
        if g["over"] is None or g["under"] is None:
            continue
        considered += 1

        line = g["over"]["line"]
        mu = line + bias_total
        sigma = sigma_total

        # Model probabilities
        p_over_model = prob_over(line, mu, sigma)
        p_under_model = prob_under(line, mu, sigma)

        # Fair (devigged) market probs (for reporting/edge; EV still uses payout odds)
        p_over_imp = implied_prob_from_american(g["over"]["american_odds"])
        p_under_imp = implied_prob_from_american(g["under"]["american_odds"])
        p_over_fair, p_under_fair = devig_two_way(p_over_imp, p_under_imp)

        # EV using actual offered odds
        ev_over = expected_value(p_over_model, g["over"]["american_odds"])
        ev_under = expected_value(p_under_model, g["under"]["american_odds"])

        # Select best EV side
        if ev_over >= ev_under:
            sel = "over"
            pick = g["over"]
            pwin = p_over_model
            ev = ev_over
        else:
            sel = "under"
            pick = g["under"]
            pwin = p_under_model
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
                args.model_version,
            ),
        )
        inserted += cur.rowcount

    conn.commit()
    conn.close()

    print(f"Using bias_total={bias_total:.3f}, sigma_total={sigma_total:.3f}")
    print(f"Considered (game,book) pairs: {considered}")
    print(f"Inserted {inserted} historical picks (duplicates ignored).")
    print(f"Model version: {args.model_version}")


if __name__ == "__main__":
    main()

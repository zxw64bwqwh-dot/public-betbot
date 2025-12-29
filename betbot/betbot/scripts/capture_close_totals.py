import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS closing_totals (
            game_id TEXT NOT NULL,
            book TEXT NOT NULL,
            close_ts_utc TEXT NOT NULL,
            close_line REAL NOT NULL,
            close_over_odds INTEGER,
            close_under_odds INTEGER,
            captured_utc TEXT NOT NULL,
            PRIMARY KEY (game_id, book)
        )
    """)


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=2)
    ap.add_argument("--days-forward", type=int, default=2)
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    ensure_tables(conn)

    captured = now_utc_iso()

    # Window of games around now.
    # Normalize kickoff_utc with replace('Z','+00:00') for consistent parsing.
    rows = conn.execute("""
        WITH window_games AS (
          SELECT game_id, kickoff_utc
          FROM games
          WHERE datetime(replace(kickoff_utc,'Z','+00:00')) >= datetime('now', ?)
            AND datetime(replace(kickoff_utc,'Z','+00:00')) <= datetime('now', ?)
        ),
        latest AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            MAX(datetime(replace(o.ts_utc,'Z','+00:00'))) AS max_ts
          FROM odds_snapshots o
          JOIN window_games g ON g.game_id=o.game_id
          WHERE o.market_type='total'
            AND o.selection IN ('over','under')
            AND datetime(replace(o.ts_utc,'Z','+00:00')) <= datetime(replace(g.kickoff_utc,'Z','+00:00'))
          GROUP BY o.game_id, o.book, o.selection
        )
        SELECT
          g.game_id,
          l.book,
          l.selection,
          o.line,
          o.american_odds,
          o.ts_utc
        FROM latest l
        JOIN odds_snapshots o
          ON o.game_id=l.game_id
         AND o.book=l.book
         AND o.selection=l.selection
         AND datetime(replace(o.ts_utc,'Z','+00:00'))=l.max_ts
        JOIN window_games g
          ON g.game_id=l.game_id
        ORDER BY g.game_id, l.book, l.selection
    """, (f"-{args.days_back} days", f"+{args.days_forward} days")).fetchall()

    # Consolidate over+under into one record per (game, book)
    by_key = {}
    for game_id, book, sel, line, odds, ts in rows:
        key = (game_id, book)
        rec = by_key.setdefault(key, {"game_id": game_id, "book": book, "ts": ts, "line": None, "over": None, "under": None})
        rec["ts"] = ts
        if sel == "over":
            rec["line"] = float(line)
            rec["over"] = int(odds) if odds is not None else None
        elif sel == "under":
            rec["line"] = float(line)
            rec["under"] = int(odds) if odds is not None else None

    upserts = 0
    skipped = 0

    for (game_id, book), rec in by_key.items():
        if rec["line"] is None:
            skipped += 1
            continue

        conn.execute("""
            INSERT INTO closing_totals (
              game_id, book, close_ts_utc, close_line, close_over_odds, close_under_odds, captured_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id, book) DO UPDATE SET
              close_ts_utc=excluded.close_ts_utc,
              close_line=excluded.close_line,
              close_over_odds=excluded.close_over_odds,
              close_under_odds=excluded.close_under_odds,
              captured_utc=excluded.captured_utc
        """, (game_id, book, rec["ts"], rec["line"], rec["over"], rec["under"], captured))
        upserts += 1

    conn.commit()
    conn.close()
    print(f"Upserted {upserts} closing totals rows. Skipped {skipped} incomplete rows.")
    

if __name__ == "__main__":
    main()

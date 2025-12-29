import argparse
import sqlite3

DB = r"C:\betbot\data\betbot.sqlite"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=30)
    args = ap.parse_args()

    conn = sqlite3.connect(DB)

    rows = conn.execute("""
        WITH completed AS (
          SELECT g.game_id, g.kickoff_utc
          FROM games g
          JOIN scores s ON s.game_id=g.game_id
          WHERE s.completed=1
            AND datetime(g.kickoff_utc) >= datetime('now', ?)
            AND datetime(g.kickoff_utc) <= datetime('now')
        ),
        snaps AS (
          SELECT
            o.game_id,
            o.book,
            COUNT(DISTINCT o.ts_utc) AS n_snaps,
            MIN((julianday(c.kickoff_utc) - julianday(o.ts_utc)) * 24 * 60) AS max_lead_mins,
            MIN(o.line) AS min_line,
            MAX(o.line) AS max_line,
            (MAX(o.line) - MIN(o.line)) AS move
          FROM odds_snapshots o
          JOIN completed c ON c.game_id=o.game_id
          WHERE o.market_type='total'
            AND o.selection='over'
            AND datetime(o.ts_utc) <= datetime(c.kickoff_utc)
          GROUP BY o.game_id, o.book
        )
        SELECT game_id, book, n_snaps,
               ROUND(max_lead_mins, 1) AS earliest_lead_mins,
               min_line, max_line, move
        FROM snaps
        ORDER BY earliest_lead_mins DESC, move DESC, n_snaps DESC;
    """, (f"-{args.days_back} days",)).fetchall()

    conn.close()

    print(f"Completed games snapshot audit (last {args.days_back} days)")
    print("game_id, book, n_snaps, earliest_lead_mins, min_line, max_line, move")
    for r in rows:
        print(r)

if __name__ == "__main__":
    main()

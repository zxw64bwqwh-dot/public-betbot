import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

def main() -> int:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT kickoff_utc, home_team, away_team, COUNT(*) AS n
        FROM games
        GROUP BY kickoff_utc, home_team, away_team
        HAVING COUNT(*) > 1
        ORDER BY n DESC, kickoff_utc
        LIMIT 50
    """).fetchall()

    print(f"Duplicate groups by (kickoff_utc, home_team, away_team): {len(rows)}")
    for r in rows:
        print(f"{r['kickoff_utc']} | {r['away_team']} @ {r['home_team']} | n={r['n']}")
        ids = conn.execute("""
            SELECT game_id
            FROM games
            WHERE kickoff_utc=? AND home_team=? AND away_team=?
            ORDER BY game_id
        """, (r["kickoff_utc"], r["home_team"], r["away_team"])).fetchall()
        for x in ids:
            print(f"  - {x['game_id']}")
    conn.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

tot = cur.execute("SELECT COUNT(*) AS n FROM scores").fetchone()["n"]
completed = cur.execute("SELECT COUNT(*) AS n FROM scores WHERE completed=1").fetchone()["n"]
joined = cur.execute("""
    SELECT COUNT(*) AS n
    FROM scores s
    JOIN games g ON g.game_id = s.game_id
    WHERE s.completed=1
""").fetchone()["n"]

print(f"scores rows: {tot}")
print(f"scores completed: {completed}")
print(f"completed scores that join to games: {joined}")

print("\nMost recent completed scores (up to 15):")
rows = cur.execute("""
    SELECT s.updated_utc, g.away_team || ' @ ' || g.home_team AS matchup,
           s.away_score, s.home_score, s.total_score, s.game_id
    FROM scores s
    JOIN games g ON g.game_id = s.game_id
    WHERE s.completed=1
    ORDER BY datetime(s.updated_utc) DESC
    LIMIT 15
""").fetchall()
for r in rows:
    print(f"{r['updated_utc']} | {r['matchup']} | {r['away_score']}-{r['home_score']} total={r['total_score']} | {r['game_id']}")

conn.close()

import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

tot = cur.execute("SELECT COUNT(*) AS n FROM games").fetchone()["n"]
future = cur.execute("""
    SELECT COUNT(*) AS n
    FROM games
    WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
""").fetchone()["n"]

minmax = cur.execute("""
    SELECT
      MIN(kickoff_utc) AS min_kickoff,
      MAX(kickoff_utc) AS max_kickoff
    FROM games
""").fetchone()

print(f"games rows: {tot}")
print(f"future games: {future}")
print(f"kickoff_utc range: {minmax['min_kickoff']}  ->  {minmax['max_kickoff']}")

print("\nNext 25 games by kickoff:")
rows = cur.execute("""
    SELECT kickoff_utc, away_team || ' @ ' || home_team AS matchup, game_id
    FROM games
    ORDER BY datetime(replace(kickoff_utc,'Z','+00:00')) ASC
    LIMIT 25
""").fetchall()
for r in rows:
    print(f"{r['kickoff_utc']} | {r['matchup']} | {r['game_id']}")

conn.close()

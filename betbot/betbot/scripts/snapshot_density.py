import sqlite3

DB = r"C:\betbot\data\betbot.sqlite"

conn = sqlite3.connect(DB)
rows = conn.execute("""
    SELECT game_id, COUNT(DISTINCT ts_utc) AS n
    FROM odds_snapshots
    WHERE market_type = 'total'
    GROUP BY game_id
    ORDER BY n DESC
""").fetchall()
conn.close()

print(rows)

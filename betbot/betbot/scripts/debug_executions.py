import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("""
SELECT model_version, COUNT(*) AS n
FROM picks
WHERE created_utc >= datetime('now', '-30 days')
GROUP BY model_version
ORDER BY n DESC;
""")

rows = cur.fetchall()
if not rows:
    print("No picks found in last 30 days.")
else:
    for r in rows:
        print(r)

conn.close()

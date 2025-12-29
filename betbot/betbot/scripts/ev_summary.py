import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("""
SELECT
  model_version,
  COUNT(*) AS n,
  ROUND(AVG(ev), 6) AS avg_ev,
  ROUND(MIN(ev), 6) AS min_ev,
  ROUND(MAX(ev), 6) AS max_ev
FROM picks
WHERE created_utc >= datetime('now', '-30 days')
  AND market_type = 'total'
GROUP BY model_version
ORDER BY n DESC;
""")

for row in cur.fetchall():
    print(row)

conn.close()

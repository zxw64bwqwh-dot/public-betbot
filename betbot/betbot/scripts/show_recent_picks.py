import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")
MODEL_VERSION = "totals_v2_best_execution"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("""
SELECT
  created_utc,
  kickoff_utc,
  book,
  market_type,
  selection,
  line,
  american_odds,
  ev,
  game_id
FROM picks
WHERE model_version = ?
ORDER BY created_utc DESC
LIMIT 20;
""", (MODEL_VERSION,))

rows = cur.fetchall()
print(f"Recent picks for {MODEL_VERSION}: {len(rows)}")
for r in rows:
    print(r)

conn.close()

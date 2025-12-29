import sqlite3
from pathlib import Path

DB = Path(r"C:\betbot\data\betbot.sqlite")
MODEL = "totals_v2_best_execution"

conn = sqlite3.connect(DB)
cur = conn.cursor()

cur.execute("""
DELETE FROM picks
WHERE model_version = ?
  AND market_type = 'total'
  AND datetime(created_utc) >= datetime('now','-28 days')
""", (MODEL,))

print("deleted", cur.rowcount)

conn.commit()
conn.close()

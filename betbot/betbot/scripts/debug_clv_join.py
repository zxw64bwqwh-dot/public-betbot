import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")
MODEL_VERSION = "totals_v2_best_execution"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("""
SELECT
  COUNT(*) AS picks_total,
  SUM(CASE WHEN ct.game_id IS NOT NULL THEN 1 ELSE 0 END) AS matched_close
FROM picks p
LEFT JOIN closing_totals ct
  ON ct.game_id = p.game_id
 AND ct.book = p.book
WHERE p.model_version = ?
  AND p.created_utc >= datetime('now', '-30 days');
""", (MODEL_VERSION,))

picks_total, matched_close = cur.fetchone()
print(f"model_version={MODEL_VERSION}")
print(f"picks_total (30d) = {picks_total}")
print(f"matched_close     = {matched_close}")

conn.close()

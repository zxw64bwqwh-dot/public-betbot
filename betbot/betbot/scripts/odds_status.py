import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Discover columns (so we don't guess wrong again)
cur.execute("PRAGMA table_info(odds_snapshots);")
cols = [r[1] for r in cur.fetchall()]
print("odds_snapshots columns:", cols)

# Use ts_utc (this is what your repo already queries in model/edge.py and model/recommend.py)
if "ts_utc" not in cols:
    raise SystemExit("ERROR: odds_snapshots has no ts_utc column. Paste the columns output above and we will adjust.")

cur.execute("""
SELECT
  book,
  market_type,
  MAX(ts_utc) AS latest_ts,
  COUNT(*) AS rows_total
FROM odds_snapshots
GROUP BY book, market_type
ORDER BY latest_ts DESC;
""")

rows = cur.fetchall()
print("\nodds_snapshots status (latest ts_utc per book/market):")
for r in rows:
    print(r)

conn.close()

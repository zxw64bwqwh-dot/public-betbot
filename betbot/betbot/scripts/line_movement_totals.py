import sqlite3

DB = r"C:\betbot\data\betbot.sqlite"

conn = sqlite3.connect(DB)

rows = conn.execute("""
WITH totals AS (
  SELECT
    game_id,
    book,
    line,
    ts_utc
  FROM odds_snapshots
  WHERE market_type='total'
    AND selection='over'
),
agg AS (
  SELECT
    game_id,
    book,
    MIN(line) AS min_line,
    MAX(line) AS max_line,
    COUNT(DISTINCT ts_utc) AS n_snaps
  FROM totals
  GROUP BY game_id, book
)
SELECT
  a.game_id,
  a.book,
  a.n_snaps,
  a.min_line,
  a.max_line,
  (a.max_line - a.min_line) AS move
FROM agg a
ORDER BY move DESC, n_snaps DESC;
""").fetchall()

conn.close()

for r in rows[:50]:
    print(r)

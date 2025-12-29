import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

latest = cur.execute("""
    SELECT MAX(datetime(replace(ts_utc,'Z','+00:00'))) AS mx
    FROM odds_snapshots
    WHERE market_type='total'
""").fetchone()["mx"]

print(f"Latest totals snapshot: {latest}")

# How many future games exist?
fg = cur.execute("""
    SELECT COUNT(*) AS n
    FROM games
    WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
""").fetchone()["n"]
print(f"Future games in games table: {fg}")

# How many distinct future games have totals odds at all?
future_with_totals = cur.execute("""
    WITH future_games AS (
      SELECT game_id
      FROM games
      WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
    )
    SELECT COUNT(DISTINCT o.game_id) AS n
    FROM odds_snapshots o
    JOIN future_games g ON g.game_id=o.game_id
    WHERE o.market_type='total'
""").fetchone()["n"]
print(f"Future games with ANY totals odds_snapshots: {future_with_totals}")

# Show per-game coverage (how many total rows per game across books/over/under)
rows = cur.execute("""
    WITH future_games AS (
      SELECT game_id, kickoff_utc, home_team, away_team
      FROM games
      WHERE datetime(replace(kickoff_utc,'Z','+00:00')) > datetime('now')
    )
    SELECT
      g.kickoff_utc,
      g.away_team || ' @ ' || g.home_team AS matchup,
      o.game_id,
      COUNT(*) AS n_rows,
      COUNT(DISTINCT o.book) AS n_books,
      SUM(CASE WHEN o.selection='over' THEN 1 ELSE 0 END) AS n_over,
      SUM(CASE WHEN o.selection='under' THEN 1 ELSE 0 END) AS n_under,
      MAX(datetime(replace(o.ts_utc,'Z','+00:00'))) AS latest_ts
    FROM future_games g
    LEFT JOIN odds_snapshots o
      ON o.game_id=g.game_id
     AND o.market_type='total'
    GROUP BY g.game_id
    ORDER BY latest_ts DESC
    LIMIT 30
""").fetchall()

print("\nFuture games totals coverage (top 30 by latest_ts):")
print("kickoff_utc | matchup | n_rows | n_books | n_over | n_under | latest_ts | game_id")
for r in rows:
    print(
        f"{r['kickoff_utc']} | {r['matchup']} | {r['n_rows']} | {r['n_books']} | "
        f"{r['n_over']} | {r['n_under']} | {r['latest_ts']} | {r['game_id']}"
    )

conn.close()

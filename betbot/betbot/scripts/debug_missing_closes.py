import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")
MODEL_VERSION = "totals_v2_best_execution"

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# Recent picks (last 30 days)
picks = cur.execute("""
SELECT pick_id, created_utc, kickoff_utc, game_id, book, market_type, selection, line, american_odds
FROM picks
WHERE model_version=?
  AND created_utc >= datetime('now', '-30 days')
ORDER BY created_utc DESC
LIMIT 20;
""", (MODEL_VERSION,)).fetchall()

print(f"Recent picks for {MODEL_VERSION}: {len(picks)}")
for p in picks:
    game_id = p["game_id"]
    book = p["book"]

    ct = cur.execute("""
    SELECT *
    FROM closing_totals
    WHERE game_id=? AND book=?
    """, (game_id, book)).fetchone()

    status = "HAS_CLOSE" if ct else "MISSING_CLOSE"
    print(f"{status} pick_id={p['pick_id']} kickoff={p['kickoff_utc']} book={book} sel={p['selection']} line={p['line']} game_id={game_id}")

    # If close exists, show close_line columns if present
    if ct:
        cols = [r[1] for r in cur.execute("PRAGMA table_info(closing_totals)").fetchall()]
        if "close_line" in cols:
            print(f"  close_line={ct['close_line']}")
        else:
            # print a small subset
            print(f"  closing_totals columns: {cols}")

conn.close()

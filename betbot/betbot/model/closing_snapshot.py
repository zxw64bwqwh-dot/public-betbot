import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]  # go up to C:\betbot
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

CLOSING_LAG_SECONDS = 5 * 60  # 5 minutes

def get_closing_total(conn, game_id: str):
    row = conn.execute(
        """
        SELECT
            o.game_id,
            o.ts_utc,
            o.line,
            o.american_odds
        FROM odds_snapshots o
        JOIN games g ON g.game_id = o.game_id
        WHERE o.game_id = ?
          AND o.market_type = 'total'
          AND o.selection = 'over'
          AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, '-' || ? || ' seconds')
        ORDER BY datetime(o.ts_utc) DESC
        LIMIT 1
        """,
        (game_id, CLOSING_LAG_SECONDS),
    ).fetchone()

    if not row:
        return None

    return {
        "game_id": row[0],
        "snapshot_utc": row[1],
        "line": float(row[2]),
        "american_odds": int(row[3]),
    }

def main():
    conn = sqlite3.connect(DB_PATH)

    test = conn.execute(
        """
        SELECT game_id
        FROM scores
        WHERE completed = 1
        LIMIT 1
        """
    ).fetchone()

    if not test:
        print("No completed games yet.")
        return

    game_id = test[0]
    snap = get_closing_total(conn, game_id)
    print("Test game:", game_id)
    print("Closing snapshot:", snap)

    conn.close()

if __name__ == "__main__":
    main()

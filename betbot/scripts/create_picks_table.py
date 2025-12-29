import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]   # C:\betbot
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

def main():
    conn = sqlite3.connect(DB_PATH)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS picks (
            pick_id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_utc TEXT NOT NULL,

            game_id TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            book TEXT NOT NULL,

            market_type TEXT NOT NULL,     -- 'total'
            selection TEXT NOT NULL,       -- 'over' or 'under'
            line REAL NOT NULL,
            american_odds INTEGER NOT NULL,
            snapshot_ts_utc TEXT NOT NULL,

            mu REAL NOT NULL,
            sigma REAL NOT NULL,
            p_win REAL NOT NULL,
            ev REAL NOT NULL,

            model_version TEXT NOT NULL
        )
    """)

    # Helpful index to de-dupe “same pick at same snapshot”
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_picks_unique
        ON picks (game_id, book, market_type, selection, line, american_odds, snapshot_ts_utc, model_version)
    """)

    conn.commit()
    conn.close()
    print("picks table ready.")

if __name__ == "__main__":
    main()

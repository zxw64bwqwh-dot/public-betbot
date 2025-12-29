import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scores (
            game_id TEXT PRIMARY KEY,
            home_score INTEGER,
            away_score INTEGER,
            total_score INTEGER,
            completed INTEGER,
            updated_utc TEXT
        )
    """)
    conn.commit()
    conn.close()
    print("scores table ready.")

if __name__ == "__main__":
    main()

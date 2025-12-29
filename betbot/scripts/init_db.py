import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"
SCHEMA_PATH = BASE_DIR / "betbot" / "schema.sql"

def main():
    DB_PATH.parent.mkdir(exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()

    print("Database initialized at:", DB_PATH)

if __name__ == "__main__":
    main()

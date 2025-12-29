import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def column_exists(conn: sqlite3.Connection, table: str, col: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == col for r in rows)


def main() -> int:
    conn = sqlite3.connect(DB_PATH)

    if not column_exists(conn, "games", "updated_utc"):
        print("Adding games.updated_utc column...")
        conn.execute("ALTER TABLE games ADD COLUMN updated_utc TEXT;")
        # Backfill existing rows so NOT NULL expectations don't break downstream logic
        conn.execute("UPDATE games SET updated_utc = COALESCE(updated_utc, datetime('now'))")
        conn.commit()
        print("Added games.updated_utc and backfilled.")
    else:
        print("games.updated_utc already exists. No change.")

    cols = conn.execute("PRAGMA table_info(games)").fetchall()
    print("games columns:")
    for c in cols:
        print(f" - {c[1]} ({c[2]}) pk={c[5]}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

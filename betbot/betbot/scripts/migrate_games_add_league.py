import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def column_exists(conn: sqlite3.Connection, table: str, col: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == col for r in rows)


def main() -> int:
    conn = sqlite3.connect(DB_PATH)

    if not column_exists(conn, "games", "league"):
        print("Adding games.league column...")
        conn.execute("ALTER TABLE games ADD COLUMN league TEXT;")
        conn.commit()
        print("Added games.league.")
    else:
        print("games.league already exists. No change.")

    # Show final schema
    cols = conn.execute("PRAGMA table_info(games)").fetchall()
    print("games columns:")
    for c in cols:
        # c = (cid, name, type, notnull, dflt_value, pk)
        print(f" - {c[1]} ({c[2]}) pk={c[5]}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

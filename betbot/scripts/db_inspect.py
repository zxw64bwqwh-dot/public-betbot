import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

def main():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    tables = cur.execute("""
        SELECT name FROM sqlite_master
        WHERE type='table'
        ORDER BY name
    """).fetchall()

    print("DB:", DB_PATH)
    print("Tables:")
    for (t,) in tables:
        print(" -", t)

    for (t,) in tables:
        cols = cur.execute(f"PRAGMA table_info({t})").fetchall()
        print(f"\n{t} columns:")
        for c in cols:
            # (cid, name, type, notnull, dflt_value, pk)
            print(" ", c[1], c[2], "PK" if c[5] else "")

    conn.close()

if __name__ == "__main__":
    main()

import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("PRAGMA table_info(picks);")
cols = cur.fetchall()

print("picks columns:")
for cid, name, ctype, notnull, dflt, pk in cols:
    print(f" - {name} ({ctype}) pk={pk}")

conn.close()

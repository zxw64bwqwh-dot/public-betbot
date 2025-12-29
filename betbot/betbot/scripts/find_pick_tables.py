import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

KEY_COLS = {"model_version", "created_utc", "game_id", "book", "selection", "bet_line"}

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
tables = [r[0] for r in cur.fetchall()]

matches = []

for t in tables:
    cur.execute(f"PRAGMA table_info({t});")
    cols = {r[1] for r in cur.fetchall()}  # column name is index 1
    overlap = cols & KEY_COLS
    if overlap:
        matches.append((t, sorted(list(overlap))))

print("DB:", DB_PATH)
print("Candidate tables (contain key columns):")
for t, overlap in matches:
    print(f" - {t}: {overlap}")

conn.close()

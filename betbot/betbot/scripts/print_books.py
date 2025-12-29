import sqlite3

DB = r"C:\betbot\data\betbot.sqlite"

conn = sqlite3.connect(DB)
rows = conn.execute("""
    SELECT book, COUNT(1) AS n
    FROM odds_snapshots
    GROUP BY book
    ORDER BY n DESC
""").fetchall()
conn.close()

print(rows)

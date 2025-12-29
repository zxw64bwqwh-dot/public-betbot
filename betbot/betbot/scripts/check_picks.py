import sqlite3

DB = r"C:\betbot\data\betbot.sqlite"

MODEL = "totals_v2_best_execution"

conn = sqlite3.connect(DB)

picks = conn.execute(
    "SELECT COUNT(*) FROM picks WHERE model_version=?",
    (MODEL,)
).fetchone()[0]

graded = conn.execute("""
    SELECT COUNT(*)
    FROM picks p
    JOIN scores s ON s.game_id = p.game_id
    WHERE p.model_version=?
      AND s.completed=1
""", (MODEL,)).fetchone()[0]

print("model_version:", MODEL)
print("picks:", picks)
print("graded:", graded)

conn.close()

import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

STADIUMS = [
    ("PHI_LFF", "Lincoln Financial Field", "PHI", "Philadelphia", "PA", 39.9008, -75.1675, 0, 0),
    ("DAL_ATS", "AT&T Stadium", "DAL", "Arlington", "TX", 32.7473, -97.0945, 1, 1),
    ("DET_FF",  "Ford Field", "DET", "Detroit", "MI", 42.3400, -83.0456, 1, 0),
]

def upsert_stadiums():
    conn = sqlite3.connect(DB_PATH)
    conn.executemany(
        """
        INSERT INTO stadiums(
          stadium_id, stadium_name, team_abbr, city, state,
          latitude, longitude, is_dome, is_retractable
        )
        VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(stadium_id) DO UPDATE SET
          stadium_name=excluded.stadium_name,
          team_abbr=excluded.team_abbr,
          city=excluded.city,
          state=excluded.state,
          latitude=excluded.latitude,
          longitude=excluded.longitude,
          is_dome=excluded.is_dome,
          is_retractable=excluded.is_retractable
        """,
        STADIUMS
    )
    conn.commit()
    conn.close()

if __name__ == "__main__":
    upsert_stadiums()
    print("Stadiums seeded.")

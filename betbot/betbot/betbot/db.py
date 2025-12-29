from pathlib import Path

# Canonical DB location (keep folder exactly as-is)
DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

def get_db_path() -> Path:
    return DB_PATH

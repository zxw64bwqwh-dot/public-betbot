import argparse
import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", required=True)
    ap.add_argument("--days-back", type=int, default=30)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Delete picks created AFTER kickoff (post-kick contamination)
    cur.execute("""
        DELETE FROM picks
        WHERE model_version=?
          AND created_utc >= datetime('now', ?)
          AND datetime(created_utc) > datetime(replace(kickoff_utc,'Z','+00:00'))
    """, (args.model_version, f"-{args.days_back} days"))

    deleted = cur.rowcount
    conn.commit()
    conn.close()

    print(
        f"Deleted {deleted} post-kick picks "
        f"for model_version={args.model_version} "
        f"(last {args.days_back} days)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

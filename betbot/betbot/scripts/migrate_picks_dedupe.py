import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def main() -> int:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # 1) Show how many duplicates exist under the new execution dedupe key
    cur.execute("""
        SELECT COUNT(*)
        FROM (
            SELECT model_version, game_id, book, market_type, selection, line, american_odds, COUNT(*) AS n
            FROM picks
            GROUP BY model_version, game_id, book, market_type, selection, line, american_odds
            HAVING n > 1
        )
    """)
    dup_groups = cur.fetchone()[0]
    print(f"Duplicate groups under execution key: {dup_groups}")

    # 2) Deduplicate by keeping the earliest created_utc per group (stable + conservative)
    # We delete rows whose pick_id is not the minimum pick_id within each group.
    cur.execute("""
        DELETE FROM picks
        WHERE pick_id IN (
            SELECT p.pick_id
            FROM picks p
            JOIN (
                SELECT
                    model_version, game_id, book, market_type, selection, line, american_odds,
                    MIN(pick_id) AS keep_pick_id
                FROM picks
                GROUP BY model_version, game_id, book, market_type, selection, line, american_odds
            ) k
              ON p.model_version = k.model_version
             AND p.game_id = k.game_id
             AND p.book = k.book
             AND p.market_type = k.market_type
             AND p.selection = k.selection
             AND p.line = k.line
             AND p.american_odds = k.american_odds
            WHERE p.pick_id != k.keep_pick_id
        )
    """)
    deleted = cur.rowcount
    print(f"Deleted duplicate rows: {deleted}")

    # 3) Create the unique index (idempotent after dedupe)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_picks_execution_dedupe
        ON picks(model_version, game_id, book, market_type, selection, line, american_odds)
    """)
    print("Unique index ux_picks_execution_dedupe is in place.")

    conn.commit()
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

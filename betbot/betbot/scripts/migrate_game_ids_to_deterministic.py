import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def det_game_id(kickoff_utc: str, away_team: str, home_team: str) -> str:
    # Matches ingest/odds.py scheme
    return f"{kickoff_utc}|{away_team}@{home_team}"


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def index_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
        (name,),
    ).fetchone()
    return row is not None


def main() -> int:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=OFF;")

    required = ["games", "odds_snapshots", "scores", "picks"]
    for t in required:
        if not table_exists(conn, t):
            raise SystemExit(f"Missing required table: {t}")

    # Build mapping old_game_id -> new_game_id from games table
    games = conn.execute("""
        SELECT game_id, kickoff_utc, home_team, away_team
        FROM games
    """).fetchall()

    mapping = {}
    collisions = 0
    for g in games:
        old = g["game_id"]
        new = det_game_id(g["kickoff_utc"], g["away_team"], g["home_team"])
        if new in mapping.values():
            collisions += 1
        mapping[old] = new

    print(f"games rows: {len(games)}")
    print(f"mapping rows: {len(mapping)}")
    if collisions:
        print(f"WARNING: {collisions} potential deterministic ID collisions (same kickoff+teams).")

    conn.execute("BEGIN;")

    # 1) Create new games table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS games_new (
            game_id TEXT PRIMARY KEY,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            league TEXT,
            updated_utc TEXT NOT NULL
        )
    """)

    # Insert transformed games
    inserted_games = 0
    for g in games:
        new_id = mapping[g["game_id"]]
        conn.execute("""
            INSERT OR REPLACE INTO games_new (game_id, kickoff_utc, home_team, away_team, league, updated_utc)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            new_id,
            g["kickoff_utc"],
            g["home_team"],
            g["away_team"],
            g.get("league", None),
            g.get("updated_utc", None),
        ))
        inserted_games += 1
    print(f"games_new inserted: {inserted_games}")

    # Helper: remap a table's game_id column into *_new tables
    def remap_table(src_table: str, dst_table: str, create_sql: str, cols_sql: str):
        conn.execute(create_sql)
        rows = conn.execute(f"SELECT {cols_sql} FROM {src_table}").fetchall()
        inserted = 0
        skipped = 0
        for r in rows:
            d = dict(r)
            old_id = d.get("game_id")
            if old_id not in mapping:
                # orphan row; skip
                skipped += 1
                continue
            d["game_id"] = mapping[old_id]

            # Build insert dynamically in column order
            cols = list(d.keys())
            placeholders = ",".join(["?"] * len(cols))
            conn.execute(
                f"INSERT INTO {dst_table} ({','.join(cols)}) VALUES ({placeholders})",
                tuple(d[c] for c in cols),
            )
            inserted += 1
        print(f"{dst_table}: inserted={inserted} skipped_orphans={skipped}")
        return inserted, skipped

    # 2) odds_snapshots_new
    remap_table(
        "odds_snapshots",
        "odds_snapshots_new",
        """
        CREATE TABLE IF NOT EXISTS odds_snapshots_new (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            ts_utc TEXT NOT NULL,
            book TEXT NOT NULL,
            market_type TEXT NOT NULL,
            selection TEXT NOT NULL,
            line REAL,
            american_odds INTEGER,
            decimal_odds REAL
        )
        """,
        "snapshot_id, game_id, ts_utc, book, market_type, selection, line, american_odds, decimal_odds",
    )

    # 3) picks_new (preserve schema you showed)
    remap_table(
        "picks",
        "picks_new",
        """
        CREATE TABLE IF NOT EXISTS picks_new (
            pick_id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_utc TEXT,
            game_id TEXT,
            kickoff_utc TEXT,
            book TEXT,
            market_type TEXT,
            selection TEXT,
            line REAL,
            american_odds INTEGER,
            snapshot_ts_utc TEXT,
            mu REAL,
            sigma REAL,
            p_win REAL,
            ev REAL,
            model_version TEXT
        )
        """,
        "pick_id, created_utc, game_id, kickoff_utc, book, market_type, selection, line, american_odds, snapshot_ts_utc, mu, sigma, p_win, ev, model_version",
    )

    # 4) scores_new
    remap_table(
        "scores",
        "scores_new",
        """
        CREATE TABLE IF NOT EXISTS scores_new (
            game_id TEXT PRIMARY KEY,
            home_score INTEGER,
            away_score INTEGER,
            total_score INTEGER,
            completed INTEGER,
            updated_utc TEXT
        )
        """,
        "game_id, home_score, away_score, total_score, completed, updated_utc",
    )

    # 5) closing_totals_new (if exists)
    if table_exists(conn, "closing_totals"):
        remap_table(
            "closing_totals",
            "closing_totals_new",
            """
            CREATE TABLE IF NOT EXISTS closing_totals_new (
                game_id TEXT NOT NULL,
                book TEXT NOT NULL,
                close_ts_utc TEXT NOT NULL,
                close_line REAL NOT NULL,
                close_over_odds INTEGER,
                close_under_odds INTEGER,
                captured_utc TEXT NOT NULL,
                PRIMARY KEY (game_id, book)
            )
            """,
            "game_id, book, close_ts_utc, close_line, close_over_odds, close_under_odds, captured_utc",
        )

    # Replace old tables
    for t in ["games", "odds_snapshots", "picks", "scores", "closing_totals"]:
        if table_exists(conn, t):
            conn.execute(f"ALTER TABLE {t} RENAME TO {t}_old;")

    conn.execute("ALTER TABLE games_new RENAME TO games;")
    conn.execute("ALTER TABLE odds_snapshots_new RENAME TO odds_snapshots;")
    conn.execute("ALTER TABLE picks_new RENAME TO picks;")
    conn.execute("ALTER TABLE scores_new RENAME TO scores;")
    if table_exists(conn, "closing_totals_new"):
        conn.execute("ALTER TABLE closing_totals_new RENAME TO closing_totals;")

    # Recreate indexes used by your code
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_ts ON odds_snapshots(ts_utc)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_game ON odds_snapshots(game_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_book_market ON odds_snapshots(book, market_type)")
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ux_picks_execution_dedupe
        ON picks(model_version, game_id, book, market_type, selection, line, american_odds)
    """)

    conn.execute("COMMIT;")
    conn.close()

    print("\nMigration complete.")
    print("Old tables preserved with *_old suffix.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

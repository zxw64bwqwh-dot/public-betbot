import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def normalize_team(name: str) -> str:
    return " ".join((name or "").strip().split())


def canonical_game_id(kickoff_utc: str, away_team: str, home_team: str) -> str:
    # kickoff_utc is already stored like "...Z" in your DB
    return f"{kickoff_utc}|{normalize_team(away_team)}@{normalize_team(home_team)}"


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (name,)
    ).fetchone()
    return row is not None


def index_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=? LIMIT 1", (name,)
    ).fetchone()
    return row is not None


def repoint_odds_snapshots(conn: sqlite3.Connection, old_id: str, new_id: str) -> int:
    cur = conn.execute(
        "UPDATE odds_snapshots SET game_id=? WHERE game_id=?",
        (new_id, old_id),
    )
    return cur.rowcount


def repoint_picks(conn: sqlite3.Connection, old_id: str, new_id: str) -> int:
    if not table_exists(conn, "picks"):
        return 0
    cur = conn.execute(
        "UPDATE picks SET game_id=? WHERE game_id=?",
        (new_id, old_id),
    )
    return cur.rowcount


def repoint_scores(conn: sqlite3.Connection, old_id: str, new_id: str) -> int:
    if not table_exists(conn, "scores"):
        return 0

    # scores has PRIMARY KEY(game_id) so conflicts can happen.
    src = conn.execute(
        "SELECT game_id, home_score, away_score, total_score, completed, updated_utc "
        "FROM scores WHERE game_id=?",
        (old_id,),
    ).fetchone()
    if not src:
        return 0

    dst = conn.execute(
        "SELECT game_id, home_score, away_score, total_score, completed, updated_utc "
        "FROM scores WHERE game_id=?",
        (new_id,),
    ).fetchone()

    # If canonical doesn't exist, just move the PK.
    if not dst:
        conn.execute("UPDATE scores SET game_id=? WHERE game_id=?", (new_id, old_id))
        return 1

    # If both exist, keep the "better" one:
    # - prefer completed=1
    # - if tied, keep the most recent updated_utc (lexicographic ISO works)
    def score_rank(r):
        completed = int(r[4] or 0)
        updated = r[5] or ""
        return (completed, updated)

    keep_new = score_rank(dst) >= score_rank(src)

    if keep_new:
        conn.execute("DELETE FROM scores WHERE game_id=?", (old_id,))
        return 1
    else:
        conn.execute("DELETE FROM scores WHERE game_id=?", (new_id,))
        conn.execute("UPDATE scores SET game_id=? WHERE game_id=?", (new_id, old_id))
        return 1


def repoint_closing_totals(conn: sqlite3.Connection, old_id: str, new_id: str) -> int:
    if not table_exists(conn, "closing_totals"):
        return 0

    # closing_totals PK is (game_id, book). Conflicts can happen per book.
    rows = conn.execute(
        "SELECT game_id, book, close_ts_utc, close_line, close_over_odds, close_under_odds, captured_utc "
        "FROM closing_totals WHERE game_id=?",
        (old_id,),
    ).fetchall()
    if not rows:
        return 0

    moved = 0
    for r in rows:
        _, book, close_ts, close_line, over_odds, under_odds, captured = r
        existing = conn.execute(
            "SELECT game_id, book, close_ts_utc, close_line, close_over_odds, close_under_odds, captured_utc "
            "FROM closing_totals WHERE game_id=? AND book=?",
            (new_id, book),
        ).fetchone()

        if not existing:
            conn.execute(
                "UPDATE closing_totals SET game_id=? WHERE game_id=? AND book=?",
                (new_id, old_id, book),
            )
            moved += 1
            continue

        # Conflict: choose row with later close_ts_utc, tie-break captured_utc
        def rank(x):
            return (x[2] or "", x[6] or "")

        if rank(existing) >= rank(r):
            # keep existing, drop old
            conn.execute(
                "DELETE FROM closing_totals WHERE game_id=? AND book=?",
                (old_id, book),
            )
        else:
            # replace existing with old values
            conn.execute(
                "DELETE FROM closing_totals WHERE game_id=? AND book=?",
                (new_id, book),
            )
            conn.execute(
                "UPDATE closing_totals SET game_id=? WHERE game_id=? AND book=?",
                (new_id, old_id, book),
            )
            moved += 1

    return moved


def ensure_unique_index(conn: sqlite3.Connection) -> None:
    # Prevent reintroducing duplicates by kickoff/home/away.
    # If there are NULLs or inconsistent spacing, fix those first (we normalize during ingest now).
    if not index_exists(conn, "ux_games_kickoff_home_away"):
        conn.execute("""
            CREATE UNIQUE INDEX ux_games_kickoff_home_away
            ON games(kickoff_utc, home_team, away_team)
        """)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.row_factory = sqlite3.Row

    # Find duplicate groups by (kickoff_utc, home_team, away_team)
    dups = conn.execute("""
        SELECT kickoff_utc, home_team, away_team, COUNT(*) AS n
        FROM games
        GROUP BY kickoff_utc, home_team, away_team
        HAVING COUNT(*) > 1
        ORDER BY kickoff_utc
    """).fetchall()

    print(f"Duplicate game groups: {len(dups)}")

    total_games_deleted = 0
    total_odds_repoint = 0
    total_picks_repoint = 0
    total_scores_repoint = 0
    total_closing_repoint = 0

    for g in dups:
        kickoff = g["kickoff_utc"]
        home = g["home_team"]
        away = g["away_team"]
        canon_id = canonical_game_id(kickoff, away, home)

        rows = conn.execute(
            "SELECT game_id FROM games WHERE kickoff_utc=? AND home_team=? AND away_team=? ORDER BY game_id",
            (kickoff, home, away),
        ).fetchall()
        ids = [r["game_id"] for r in rows]

        # Ensure canonical row exists
        if canon_id not in ids:
            print(f"\n{kickoff} | {away} @ {home}")
            print(f"  creating canonical: {canon_id}")
            if not args.dry_run:
                # Copy minimal columns + preserve league/stadium/updated if present
                cols = [r[1] for r in conn.execute("PRAGMA table_info(games)").fetchall()]
                payload = {"game_id": canon_id, "kickoff_utc": kickoff, "home_team": home, "away_team": away}

                if "league" in cols:
                    league = conn.execute(
                        "SELECT league FROM games WHERE kickoff_utc=? AND home_team=? AND away_team=? LIMIT 1",
                        (kickoff, home, away),
                    ).fetchone()
                    payload["league"] = league["league"] if league else None

                if "stadium_id" in cols:
                    payload["stadium_id"] = None

                if "updated_utc" in cols:
                    payload["updated_utc"] = datetime.utcnow().isoformat() + "+00:00"

                insert_cols = list(payload.keys())
                placeholders = ",".join(["?"] * len(insert_cols))
                conn.execute(
                    f"INSERT INTO games ({','.join(insert_cols)}) VALUES ({placeholders})",
                    [payload[c] for c in insert_cols],
                )

            ids.append(canon_id)

        # Repoint everything to canonical, then delete all non-canonical game rows
        print(f"\n{kickoff} | {away} @ {home}")
        print(f"  canonical: {canon_id}")
        print(f"  group ids: {ids}")

        for old_id in ids:
            if old_id == canon_id:
                continue

            if not args.dry_run:
                total_odds_repoint += repoint_odds_snapshots(conn, old_id, canon_id)
                total_picks_repoint += repoint_picks(conn, old_id, canon_id)
                total_scores_repoint += repoint_scores(conn, old_id, canon_id)
                total_closing_repoint += repoint_closing_totals(conn, old_id, canon_id)

                # delete duplicate game row
                conn.execute("DELETE FROM games WHERE game_id=?", (old_id,))
                total_games_deleted += 1
            else:
                print(f"  would repoint/delete: {old_id} -> {canon_id}")

    # Add unique index to prevent recurrence
    if not args.dry_run:
        ensure_unique_index(conn)

    if not args.dry_run:
        conn.commit()
    conn.close()

    print("\nSummary:")
    print(f"  games deleted: {total_games_deleted}")
    print(f"  odds_snapshots repointed: {total_odds_repoint}")
    print(f"  picks repointed: {total_picks_repoint}")
    print(f"  scores repointed: {total_scores_repoint}")
    print(f"  closing_totals repointed: {total_closing_repoint}")
    print(f"  unique index ux_games_kickoff_home_away: {'created/exists' if not args.dry_run else 'dry-run'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

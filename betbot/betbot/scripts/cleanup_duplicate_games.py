import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def is_probably_hashed(game_id: str) -> bool:
    # Your older IDs look like 32 hex chars (md5-ish)
    gid = (game_id or "").strip()
    if len(gid) != 32:
        return False
    return all(c in "0123456789abcdef" for c in gid.lower())


def score_keeper(conn: sqlite3.Connection, gid: str) -> int:
    # Higher score = more likely to keep
    score = 0

    # Prefer ids already referenced by picks/scores/closing_totals
    n_picks = conn.execute("SELECT COUNT(*) FROM picks WHERE game_id=?", (gid,)).fetchone()[0]
    n_scores = conn.execute("SELECT COUNT(*) FROM scores WHERE game_id=?", (gid,)).fetchone()[0]
    n_close = conn.execute("SELECT COUNT(*) FROM closing_totals WHERE game_id=?", (gid,)).fetchone()[0]
    n_odds = conn.execute("SELECT COUNT(*) FROM odds_snapshots WHERE game_id=?", (gid,)).fetchone()[0]

    score += 1000 * int(n_picks > 0)
    score += 500 * int(n_scores > 0)
    score += 200 * int(n_close > 0)
    score += min(n_odds, 100)  # small tie-breaker

    # Prefer hashed legacy id if present (keeps continuity with existing history)
    if is_probably_hashed(gid):
        score += 50

    # Prefer "shorter" ids (hashed beats deterministic kickoff|away@home)
    score += max(0, 40 - len(gid))

    return score


def main() -> int:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # Find duplicate groups by natural key (kickoff+teams)
    dups = conn.execute("""
        SELECT kickoff_utc, home_team, away_team, COUNT(*) AS n
        FROM games
        GROUP BY kickoff_utc, home_team, away_team
        HAVING COUNT(*) > 1
        ORDER BY n DESC, kickoff_utc
    """).fetchall()

    print(f"Duplicate game groups: {len(dups)}")
    if not dups:
        conn.close()
        return 0

    total_deleted_games = 0
    total_repointed = {"picks": 0, "scores": 0, "closing_totals": 0, "odds_snapshots": 0}

    for g in dups:
        kickoff = g["kickoff_utc"]
        home = g["home_team"]
        away = g["away_team"]

        rows = conn.execute("""
            SELECT game_id
            FROM games
            WHERE kickoff_utc=? AND home_team=? AND away_team=?
        """, (kickoff, home, away)).fetchall()
        ids = [r["game_id"] for r in rows]

        # Choose keeper by scoring
        scored = sorted([(score_keeper(conn, gid), gid) for gid in ids], reverse=True)
        keeper = scored[0][1]
        losers = [gid for (_, gid) in scored[1:]]

        print(f"\n{kickoff} | {away} @ {home}")
        print(f"  keeper: {keeper}")
        for gid in losers:
            print(f"  delete: {gid}")

        # Repoint dependent tables from loser -> keeper, then delete loser rows
        conn.execute("BEGIN")
        try:
            for loser in losers:
                # repoint picks
                c = conn.execute("UPDATE picks SET game_id=? WHERE game_id=?", (keeper, loser)).rowcount
                total_repointed["picks"] += c

                # repoint scores
                c = conn.execute("UPDATE scores SET game_id=? WHERE game_id=?", (keeper, loser)).rowcount
                total_repointed["scores"] += c

                # repoint closing_totals (pk is (game_id, book); handle conflicts by deleting loser first if needed)
                # Approach: delete any keeper duplicates for same book? safer: move rows only where keeper doesn't already have it.
                loser_books = conn.execute("SELECT book FROM closing_totals WHERE game_id=?", (loser,)).fetchall()
                for lb in loser_books:
                    book = lb[0]
                    exists = conn.execute(
                        "SELECT 1 FROM closing_totals WHERE game_id=? AND book=? LIMIT 1",
                        (keeper, book),
                    ).fetchone()
                    if exists:
                        # keeper already has this book; delete loser row
                        conn.execute("DELETE FROM closing_totals WHERE game_id=? AND book=?", (loser, book))
                    else:
                        conn.execute("UPDATE closing_totals SET game_id=? WHERE game_id=? AND book=?", (keeper, loser, book))
                        total_repointed["closing_totals"] += 1

                # repoint odds_snapshots
                c = conn.execute("UPDATE odds_snapshots SET game_id=? WHERE game_id=?", (keeper, loser)).rowcount
                total_repointed["odds_snapshots"] += c

                # finally delete the loser game row
                conn.execute("DELETE FROM games WHERE game_id=?", (loser,))
                total_deleted_games += 1

            conn.commit()
        except Exception:
            conn.rollback()
            raise

    print("\nSummary:")
    print(f"  games deleted: {total_deleted_games}")
    print(f"  picks repointed: {total_repointed['picks']}")
    print(f"  scores repointed: {total_repointed['scores']}")
    print(f"  closing_totals repointed: {total_repointed['closing_totals']}")
    print(f"  odds_snapshots repointed: {total_repointed['odds_snapshots']}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

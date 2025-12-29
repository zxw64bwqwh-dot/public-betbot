import argparse
import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", required=True)
    ap.add_argument("--limit", type=int, default=50)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    batch = cur.execute("""
        SELECT MAX(captured_utc) AS max_cap
        FROM candidates_totals
        WHERE model_version=?
    """, (args.model_version,)).fetchone()

    if not batch or not batch["max_cap"]:
        print("No candidates_totals rows found for that model_version.")
        return 0

    cap = batch["max_cap"]
    rows = cur.execute("""
        SELECT
            captured_utc, kickoff_utc, book, selection, line, american_odds, ev, p_win, ts_utc, game_id
        FROM candidates_totals
        WHERE model_version=? AND captured_utc=?
        ORDER BY ev DESC
        LIMIT ?
    """, (args.model_version, cap, args.limit)).fetchall()

    print(f"Most recent candidates batch: {cap}")
    print("kickoff_utc | book | sel | line | odds | ev | p_win | ts_utc | game_id")
    for r in rows:
        print(
            f"{r['kickoff_utc']} | {r['book']} | {r['selection']} | "
            f"{float(r['line']):5.1f} | {int(r['american_odds']):+d} | "
            f"{float(r['ev']):+.3f} | {float(r['p_win']):.3f} | {r['ts_utc']} | {r['game_id']}"
        )

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

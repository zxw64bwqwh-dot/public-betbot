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
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute("""
        SELECT ev
        FROM candidates_totals
        WHERE model_version=?
          AND captured_utc >= datetime('now', ?)
    """, (args.model_version, f"-{args.days_back} days")).fetchall()

    if not rows:
        print("No candidates found in the requested window.")
        return 0

    evs = [float(r["ev"]) for r in rows]
    n = len(evs)

    batches = cur.execute("""
        SELECT COUNT(DISTINCT captured_utc) AS n_batches
        FROM candidates_totals
        WHERE model_version=?
          AND captured_utc >= datetime('now', ?)
    """, (args.model_version, f"-{args.days_back} days")).fetchone()["n_batches"]

    def count_ge(x: float) -> int:
        return sum(1 for v in evs if v >= x)

    print(f"Candidates summary: model_version={args.model_version} (last {args.days_back} days)")
    print(f"rows={n}  batches={batches}")
    print(f"ev_min={min(evs):+.4f}  ev_avg={sum(evs)/n:+.4f}  ev_max={max(evs):+.4f}")
    print(f"count ev>=0.00: {count_ge(0.00)}")
    print(f"count ev>=0.01: {count_ge(0.01)}")
    print(f"count ev>=0.02: {count_ge(0.02)}")
    print(f"count ev>=0.03: {count_ge(0.03)}")

    top = cur.execute("""
        SELECT captured_utc, kickoff_utc, book, selection, line, american_odds, ev, ts_utc, game_id
        FROM candidates_totals
        WHERE model_version=?
          AND captured_utc >= datetime('now', ?)
        ORDER BY ev DESC
        LIMIT 10
    """, (args.model_version, f"-{args.days_back} days")).fetchall()

    print("\nTop 10 EV candidates:")
    print("captured_utc | kickoff_utc | book | sel | line | odds | ev | ts_utc | game_id")
    for r in top:
        print(
            f"{r['captured_utc']} | {r['kickoff_utc']} | {r['book']} | {r['selection']} | "
            f"{float(r['line']):5.1f} | {int(r['american_odds']):+d} | {float(r['ev']):+.3f} | "
            f"{r['ts_utc']} | {r['game_id']}"
        )

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

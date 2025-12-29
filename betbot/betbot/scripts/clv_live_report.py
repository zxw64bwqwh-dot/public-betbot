import argparse
import sqlite3
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def clv_signed(selection: str, bet_line: float, other_line: float) -> float:
    sel = (selection or "").strip().lower()
    if sel == "under":
        return bet_line - other_line
    if sel == "over":
        return other_line - bet_line
    return 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", required=True)
    ap.add_argument("--days-back", type=int, default=30)
    ap.add_argument("--include-future", action="store_true", help="Include games that haven't kicked yet.")
    ap.add_argument("--include-postkick", action="store_true", help="Include picks logged after kickoff (normally excluded).")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Exclude future games unless requested
    future_clause = ""
    if not args.include_future:
        future_clause = "AND datetime(replace(p.kickoff_utc,'Z','+00:00')) <= datetime('now')"

    # Exclude post-kick picks unless requested
    postkick_clause = ""
    if not args.include_postkick:
        postkick_clause = "AND datetime(p.created_utc) <= datetime(replace(p.kickoff_utc,'Z','+00:00'))"

    rows = cur.execute(f"""
        SELECT
            p.pick_id, p.created_utc, p.kickoff_utc, p.book, p.selection,
            p.line AS bet_line, p.game_id
        FROM picks p
        WHERE p.model_version=?
          AND p.created_utc >= datetime('now', ?)
          {future_clause}
          {postkick_clause}
        ORDER BY p.created_utc DESC
    """, (args.model_version, f"-{args.days_back} days")).fetchall()

    print(
        f"Live CLV report: model_version={args.model_version} "
        f"(last {args.days_back} days) "
        f"include_future={bool(args.include_future)} "
        f"include_postkick={bool(args.include_postkick)}"
    )
    print("created_utc | kickoff_utc | book | selection | bet_line | latest_line | live_clv | lead_mins | game_id")

    clvs = []
    shown = 0

    for r in rows:
        game_id = r["game_id"]
        book = r["book"]
        sel = r["selection"]
        bet_line = float(r["bet_line"])

        latest = cur.execute("""
            SELECT line
            FROM odds_snapshots
            WHERE game_id=? AND book=? AND market_type='total' AND selection=?
            ORDER BY datetime(replace(ts_utc,'Z','+00:00')) DESC
            LIMIT 1
        """, (game_id, book, sel)).fetchone()

        if not latest or latest["line"] is None:
            continue

        latest_line = float(latest["line"])
        live = clv_signed(sel, bet_line, latest_line)
        clvs.append(live)

        lead = cur.execute("""
            SELECT (julianday(replace(?,'Z','+00:00')) - julianday(?)) * 24.0 * 60.0
        """, (r["kickoff_utc"], r["created_utc"])).fetchone()[0]
        lead_mins = float(lead) if lead is not None else 0.0

        print(f"{r['created_utc']} | {r['kickoff_utc']} | {book} | {sel} | {bet_line:5.1f} | {latest_line:5.1f} | {live:+.2f} | {lead_mins:7.1f} | {game_id}")
        shown += 1

    avg = (sum(clvs) / len(clvs)) if clvs else 0.0
    print(f"\nAvg live CLV (signed): {avg:+.3f} over {shown} picks")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

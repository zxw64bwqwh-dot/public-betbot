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
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Only valid executions: created <= kickoff
    picks = cur.execute("""
        SELECT
            pick_id, created_utc, kickoff_utc, game_id, book, market_type, selection,
            line AS bet_line, american_odds
        FROM picks
        WHERE model_version=?
          AND created_utc >= datetime('now', ?)
          AND datetime(created_utc) <= datetime(replace(kickoff_utc,'Z','+00:00'))
        ORDER BY datetime(replace(kickoff_utc,'Z','+00:00')) DESC, created_utc DESC
    """, (args.model_version, f"-{args.days_back} days")).fetchall()

    pending = []
    closed = []

    for p in picks:
        kickoff_dt = cur.execute(
            "SELECT datetime(replace(?,'Z','+00:00')) <= datetime('now')",
            (p["kickoff_utc"],)
        ).fetchone()[0]
        is_closed = bool(kickoff_dt)
        (closed if is_closed else pending).append(p)

    print(f"CLV dashboard: model_version={args.model_version} (last {args.days_back} days)")
    print("\n== CLOSED (true close vs closing_totals) ==")
    print("kickoff_utc | book | selection | bet_line | close_line | true_clv | lead_mins | game_id")

    true_clvs = []
    for p in closed:
        ct = cur.execute("""
            SELECT close_line
            FROM closing_totals
            WHERE game_id=? AND book=?
        """, (p["game_id"], p["book"])).fetchone()
        if not ct:
            continue

        bet_line = float(p["bet_line"])
        close_line = float(ct["close_line"])
        true_clv = clv_signed(p["selection"], bet_line, close_line)
        true_clvs.append(true_clv)

        lead = cur.execute("""
            SELECT (julianday(replace(?,'Z','+00:00')) - julianday(?)) * 24.0 * 60.0
        """, (p["kickoff_utc"], p["created_utc"])).fetchone()[0]
        lead_mins = float(lead) if lead is not None else 0.0

        print(f"{p['kickoff_utc']} | {p['book']} | {p['selection']} | {bet_line:5.1f} | {close_line:5.1f} | {true_clv:+.2f} | {lead_mins:7.1f} | {p['game_id']}")

    avg_true = (sum(true_clvs) / len(true_clvs)) if true_clvs else 0.0
    print(f"\nAvg true CLV (signed): {avg_true:+.3f} over {len(true_clvs)} closed picks")

    print("\n== PENDING (live CLV vs latest market line) ==")
    print("kickoff_utc | book | selection | bet_line | latest_line | live_clv | lead_mins | game_id")

    live_clvs = []
    for p in pending:
        latest = cur.execute("""
            SELECT line
            FROM odds_snapshots
            WHERE game_id=? AND book=? AND market_type='total' AND selection=?
            ORDER BY datetime(replace(ts_utc,'Z','+00:00')) DESC
            LIMIT 1
        """, (p["game_id"], p["book"], p["selection"])).fetchone()
        if not latest or latest["line"] is None:
            continue

        bet_line = float(p["bet_line"])
        latest_line = float(latest["line"])
        live_clv = clv_signed(p["selection"], bet_line, latest_line)
        live_clvs.append(live_clv)

        lead = cur.execute("""
            SELECT (julianday(replace(?,'Z','+00:00')) - julianday(?)) * 24.0 * 60.0
        """, (p["kickoff_utc"], p["created_utc"])).fetchone()[0]
        lead_mins = float(lead) if lead is not None else 0.0

        print(f"{p['kickoff_utc']} | {p['book']} | {p['selection']} | {bet_line:5.1f} | {latest_line:5.1f} | {live_clv:+.2f} | {lead_mins:7.1f} | {p['game_id']}")

    avg_live = (sum(live_clvs) / len(live_clvs)) if live_clvs else 0.0
    print(f"\nAvg live CLV (signed): {avg_live:+.3f} over {len(live_clvs)} pending picks")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

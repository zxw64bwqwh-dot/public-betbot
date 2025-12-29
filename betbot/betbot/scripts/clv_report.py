import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", required=True)
    ap.add_argument("--days-back", type=int, default=30)
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # Closed CLV uses closing_totals (latest pre-kick snapshot per (game, book))
    rows = conn.execute(
        """
        SELECT
          p.kickoff_utc,
          p.book,
          p.selection,
          p.line AS bet_line,
          ct.close_line AS close_line,
          CASE
            WHEN p.selection='over'  THEN (ct.close_line - p.line)
            WHEN p.selection='under' THEN (p.line - ct.close_line)
            ELSE NULL
          END AS clv,
          (julianday(p.kickoff_utc) - julianday(p.created_utc)) * 24*60 AS bet_lead_mins,
          p.game_id
        FROM picks p
        JOIN closing_totals ct
          ON ct.game_id = p.game_id
         AND ct.book    = p.book
        WHERE p.model_version = ?
          AND p.market_type   = 'total'
          AND datetime(p.created_utc) >= datetime('now', ?)
          AND datetime(p.kickoff_utc) <= datetime('now')
        ORDER BY datetime(p.kickoff_utc) DESC, datetime(p.created_utc) DESC
        """,
        (args.model_version, f"-{args.days_back} days"),
    ).fetchall()

    print(f"CLV report: model_version={args.model_version} (last {args.days_back} days)")
    print("kickoff_utc | book | selection | bet_line | close_line | clv | bet_lead_mins | game_id")

    clvs = []
    for r in rows:
        kickoff = r["kickoff_utc"]
        book = r["book"]
        sel = r["selection"]
        bet_line = r["bet_line"]
        close_line = r["close_line"]
        clv = r["clv"]
        lead = r["bet_lead_mins"]
        gid = r["game_id"]
        if clv is not None:
            clvs.append(float(clv))
        print(
            f"{kickoff} | {book} | {sel} | {bet_line:5.1f} | {close_line:5.1f} | {clv:+.2f} | {lead:7.1f} | {gid}"
        )

    if clvs:
        avg = sum(clvs) / len(clvs)
        print(f"\nAvg CLV (signed): {avg:+.3f} over {len(clvs)} picks")
    else:
        print(f"\nAvg CLV (signed): +0.000 over 0 picks")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

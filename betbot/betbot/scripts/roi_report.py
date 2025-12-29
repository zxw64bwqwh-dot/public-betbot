import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def american_profit(american_odds: int) -> float:
    """
    Profit in units for a 1-unit stake when the bet wins.
    +150 -> +1.5 units
    -110 -> +0.9091 units
    """
    a = int(american_odds)
    if a > 0:
        return a / 100.0
    else:
        return 100.0 / abs(a)


def grade_total(selection: str, line: float, total_score: int) -> str:
    """
    Returns: 'W', 'L', or 'P' (push)
    """
    sel = (selection or "").lower()
    if total_score is None:
        return "U"  # ungraded
    if float(total_score) == float(line):
        return "P"
    if sel == "over":
        return "W" if total_score > line else "L"
    if sel == "under":
        return "W" if total_score < line else "L"
    return "U"


def iso_to_dt(ts: str) -> datetime:
    return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-version", required=True)
    ap.add_argument("--days-back", type=int, default=30)
    ap.add_argument("--include-postkick", action="store_true", help="Include picks created after kickoff (not recommended).")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # Pull recent picks and join to games + scores
    rows = conn.execute(
        """
        SELECT
          p.pick_id,
          p.created_utc,
          p.model_version,
          p.game_id,
          p.book,
          p.market_type,
          p.selection,
          p.line,
          p.american_odds,
          g.kickoff_utc,
          s.total_score,
          s.completed
        FROM picks p
        JOIN games g ON g.game_id = p.game_id
        LEFT JOIN scores s ON s.game_id = p.game_id
        WHERE p.model_version = ?
          AND p.market_type = 'total'
          AND datetime(g.kickoff_utc) >= datetime('now', ?)
        ORDER BY datetime(g.kickoff_utc) DESC, datetime(p.created_utc) DESC
        LIMIT ?
        """,
        (args.model_version, f"-{args.days_back} days", args.limit),
    ).fetchall()

    graded = []
    skipped_postkick = 0
    for r in rows:
        kickoff = iso_to_dt(r["kickoff_utc"])
        created = iso_to_dt(r["created_utc"])
        lead_mins = (kickoff - created).total_seconds() / 60.0

        if (lead_mins < 0) and (not args.include_postkick):
            skipped_postkick += 1
            continue

        if r["total_score"] is None or int(r["completed"] or 0) != 1:
            continue  # ungraded

        result = grade_total(r["selection"], float(r["line"]), int(r["total_score"]))
        if result == "U":
            continue

        if result == "W":
            profit = american_profit(int(r["american_odds"]))
        elif result == "L":
            profit = -1.0
        else:  # Push
            profit = 0.0

        graded.append(
            {
                "kickoff_utc": r["kickoff_utc"],
                "book": r["book"],
                "selection": r["selection"],
                "line": float(r["line"]),
                "odds": int(r["american_odds"]),
                "total_score": int(r["total_score"]),
                "result": result,
                "profit_units": profit,
                "lead_mins": lead_mins,
                "game_id": r["game_id"],
            }
        )

    conn.close()

    # Summary
    n = len(graded)
    units = sum(x["profit_units"] for x in graded)
    wins = sum(1 for x in graded if x["result"] == "W")
    losses = sum(1 for x in graded if x["result"] == "L")
    pushes = sum(1 for x in graded if x["result"] == "P")
    roi = (units / n) if n else 0.0

    print(f"ROI report: model_version={args.model_version} (last {args.days_back} days)")
    print(f"graded={n}  wins={wins} losses={losses} pushes={pushes}  units={units:+.3f}  ROI={roi:+.3%}")
    if skipped_postkick:
        print(f"skipped_postkick={skipped_postkick} (use --include-postkick to include)")

    print("")
    print("kickoff_utc | book | pick | line | odds | score | result | profit | lead_mins | game_id")
    for x in graded[:50]:
        pick = f"{x['selection'].upper()}"
        print(
            f"{x['kickoff_utc']} | {x['book']} | {pick} | {x['line']:5.1f} | {x['odds']:+4d} | "
            f"{x['total_score']:2d} | {x['result']} | {x['profit_units']:+.3f} | {x['lead_mins']:7.1f} | {x['game_id']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

# DB: C:\betbot\data\betbot.sqlite
BASE_DIR = Path(__file__).resolve().parents[2]  # C:\betbot
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

MODEL_VERSION_DEFAULT = "totals_v1_book_weighted_params"
CLOSING_LAG_SECONDS = 300  # closing snapshot cutoff: kickoff - 5 minutes


def american_to_decimal(american: int) -> float:
    if american == 0:
        raise ValueError("american odds cannot be 0")
    if american > 0:
        return 1.0 + (american / 100.0)
    return 1.0 + (100.0 / abs(american))


def profit_for_pick(win: bool, american: int, risk: float = 1.0) -> float:
    if win:
        return risk * (american_to_decimal(american) - 1.0)
    return -risk


def is_push(line: float, final_total: int) -> bool:
    return float(final_total) == float(line)


def pick_wins(selection: str, line: float, final_total: int) -> bool:
    if selection == "over":
        return final_total > line
    if selection == "under":
        return final_total < line
    raise ValueError(f"Unknown selection: {selection}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=30)
    ap.add_argument("--model-version", type=str, default=MODEL_VERSION_DEFAULT)
    ap.add_argument("--risk", type=float, default=1.0)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)

    since = datetime.now(timezone.utc) - timedelta(days=args.days_back)
    since_iso = since.isoformat()

    # Pull picks with scores + compute closing line (over-side total line at closing snapshot)
    rows = conn.execute(
        f"""
        WITH closing AS (
          SELECT
            o.game_id,
            o.book,
            MAX(datetime(o.ts_utc)) AS max_ts
          FROM odds_snapshots o
          JOIN games g ON g.game_id = o.game_id
          WHERE o.market_type='total'
            AND o.selection='over'
            AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, '-' || {CLOSING_LAG_SECONDS} || ' seconds')
          GROUP BY o.game_id, o.book
        ),
        close_line AS (
          SELECT
            c.game_id,
            c.book,
            o.line AS closing_line
          FROM closing c
          JOIN odds_snapshots o
            ON o.game_id=c.game_id
           AND o.book=c.book
           AND o.selection='over'
           AND o.market_type='total'
           AND datetime(o.ts_utc)=c.max_ts
        )
        SELECT
          p.pick_id,
          p.game_id,
          p.kickoff_utc,
          p.book,
          p.selection,
          p.line,
          p.american_odds,
          p.ev,
          s.total_score,
          cl.closing_line
        FROM picks p
        JOIN scores s ON s.game_id = p.game_id AND s.completed=1
        LEFT JOIN close_line cl ON cl.game_id = p.game_id AND cl.book = p.book
        WHERE p.market_type='total'
          AND p.model_version=?
          AND datetime(p.kickoff_utc) >= datetime(?)
        ORDER BY datetime(p.kickoff_utc) ASC, p.pick_id ASC
        """,
        (args.model_version, since_iso),
    ).fetchall()

    if not rows:
        print("No graded picks found for that window/model_version yet.")
        conn.close()
        return

    bets = wins = losses = pushes = 0
    profit = 0.0
    stake = 0.0

    clv_sum = 0.0
    clv_n = 0

    for (
        pick_id,
        game_id,
        kickoff_utc,
        book,
        selection,
        line,
        american_odds,
        ev,
        total_score,
        closing_line,
    ) in rows:
        bets += 1
        stake += args.risk

        final_total = int(total_score)
        line_f = float(line)
        amer = int(american_odds)

        # Profit
        if is_push(line_f, final_total):
            pushes += 1
            this_profit = 0.0
        else:
            win = pick_wins(selection, line_f, final_total)
            if win:
                wins += 1
            else:
                losses += 1
            this_profit = profit_for_pick(win, amer, risk=args.risk)

        profit += this_profit

        # CLV (sign-corrected: positive is good)
        if closing_line is not None:
            cl = float(closing_line)
            if selection == "over":
                clv = line_f - cl  # lower bet line is better for over
            else:
                clv = cl - line_f  # higher closing line is better for under
            clv_sum += clv
            clv_n += 1

    roi = (profit / stake) if stake > 0 else 0.0
    hit_rate = (wins / (wins + losses)) if (wins + losses) > 0 else 0.0
    avg_clv = (clv_sum / clv_n) if clv_n > 0 else 0.0

    print("Backtest totals_v1 (graded + CLV)")
    print(f"Model version: {args.model_version}")
    print(f"Window: last {args.days_back} days (kickoff_utc), graded only\n")

    print(f"Bets: {bets}  Wins: {wins}  Losses: {losses}  Pushes: {pushes}")
    print(f"Hit rate (ex push): {hit_rate:.3f}")
    print(f"Total stake: {stake:.2f} units")
    print(f"Total profit: {profit:.3f} units")
    print(f"ROI: {roi:.3f}")

    if clv_n > 0:
        print(f"Avg CLV (points, sign-corrected): {avg_clv:.3f} over {clv_n} bets")
    else:
        print("Avg CLV: unavailable (no closing lines found)")

    conn.close()


if __name__ == "__main__":
    main()

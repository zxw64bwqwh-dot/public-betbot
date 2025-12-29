import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# C:\betbot\data\betbot.sqlite
BASE_DIR = Path(__file__).resolve().parents[2]  # C:\betbot
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

# Closing rule
CLOSING_LAG_SECONDS = 300  # 5 minutes

# Minimum sample for sigma per book
MIN_SAMPLES_FOR_SIGMA = 5

# Recency weighting half-life in days (recent games matter more)
HALF_LIFE_DAYS = 21.0


def parse_utc(ts: str) -> datetime:
    s = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def weight_for_kickoff(kickoff_utc: str) -> float:
    """
    Exponential decay weights with half-life HALF_LIFE_DAYS.
    """
    now = datetime.now(timezone.utc)
    k = parse_utc(kickoff_utc)
    age_days = max(0.0, (now - k).total_seconds() / 86400.0)
    lam = math.log(2.0) / HALF_LIFE_DAYS
    return math.exp(-lam * age_days)


def wmean(xs, ws) -> float:
    s = sum(ws)
    return sum(x * w for x, w in zip(xs, ws)) / s


def wvar(xs, ws, mu) -> float:
    """
    Weighted variance (population-style). Good enough for calibration.
    """
    s = sum(ws)
    return sum(w * (x - mu) ** 2 for x, w in zip(xs, ws)) / s


def upsert_param(conn, key: str, value: float):
    conn.execute(
        """
        INSERT INTO model_params (key, value, updated_utc)
        VALUES (?, ?, datetime('now'))
        ON CONFLICT(key) DO UPDATE SET
          value=excluded.value,
          updated_utc=excluded.updated_utc
        """,
        (key, float(value)),
    )


def main():
    conn = sqlite3.connect(DB_PATH)

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS model_params (
            key TEXT PRIMARY KEY,
            value REAL,
            updated_utc TEXT
        )
        """
    )

    # Pull residuals per book using closing snapshot for totals
    rows = conn.execute(
        f"""
        WITH closing AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            MAX(datetime(o.ts_utc)) AS max_ts
          FROM odds_snapshots o
          JOIN games g ON g.game_id = o.game_id
          WHERE o.market_type = 'total'
            AND o.selection = 'over'
            AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, '-' || {CLOSING_LAG_SECONDS} || ' seconds')
          GROUP BY o.game_id, o.book, o.selection
        )
        SELECT
          s.game_id,
          g.kickoff_utc,
          c.book,
          s.total_score,
          o.line
        FROM scores s
        JOIN games g ON g.game_id = s.game_id
        JOIN closing c ON c.game_id = s.game_id
        JOIN odds_snapshots o
          ON o.game_id = c.game_id
         AND o.book = c.book
         AND o.selection = 'over'
         AND o.market_type = 'total'
         AND datetime(o.ts_utc) = c.max_ts
        WHERE s.completed = 1
        """
    ).fetchall()

    if not rows:
        print("No completed games with a valid closing total snapshot yet.")
        conn.close()
        return

    # Group residuals by book
    by_book = {}
    for game_id, kickoff_utc, book, total_score, line in rows:
        r = float(total_score) - float(line)
        w = weight_for_kickoff(kickoff_utc)
        by_book.setdefault(book, []).append((r, w))

    total_residuals = []
    total_weights = []

    for book, items in by_book.items():
        residuals = [r for r, _w in items]
        weights = [w for _r, w in items]
        n = len(residuals)

        bias = wmean(residuals, weights)

        upsert_param(conn, f"bias_total__{book}", bias)
        upsert_param(conn, f"n_total_residuals__{book}", float(n))

        if n >= MIN_SAMPLES_FOR_SIGMA:
            var = wvar(residuals, weights, bias)
            sigma = math.sqrt(max(1e-9, var))
            upsert_param(conn, f"sigma_total__{book}", sigma)

        # also accumulate for global fallback
        total_residuals.extend(residuals)
        total_weights.extend(weights)

    # Global fallback params (weighted)
    n_all = len(total_residuals)
    bias_all = wmean(total_residuals, total_weights)
    upsert_param(conn, "bias_total", bias_all)
    upsert_param(conn, "n_total_residuals", float(n_all))

    if n_all >= MIN_SAMPLES_FOR_SIGMA:
        var_all = wvar(total_residuals, total_weights, bias_all)
        sigma_all = math.sqrt(max(1e-9, var_all))
        upsert_param(conn, "sigma_total", sigma_all)

    conn.commit()
    conn.close()

    print(f"Books calibrated: {len(by_book)}")
    for book, items in sorted(by_book.items(), key=lambda kv: kv[0]):
        n = len(items)
        print(f"  {book}: residual samples {n}")

    print(f"\nGlobal residual samples: {n_all}")
    print(f"Global Bias (weighted): {bias_all:.3f}")
    if n_all >= MIN_SAMPLES_FOR_SIGMA:
        print(f"Global Sigma (weighted): {sigma_all:.3f}")
    else:
        print(f"Global Sigma: not computed (need {MIN_SAMPLES_FOR_SIGMA}+ samples; have {n_all}).")


if __name__ == "__main__":
    main()

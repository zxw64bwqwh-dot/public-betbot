import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import math

from datetime import datetime, timezone, timedelta

def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat((ts or "").replace("Z", "+00:00"))

def get_latest_prekick_total_snapshot_ts(conn, game_id: str, book: str, kickoff_utc: str, *, buffer_mins: int = 60) -> str | None:
    """
    Return the latest ts_utc for totals (over/under) strictly before kickoff - buffer.
    """
    kdt = _parse_iso(kickoff_utc)
    cutoff = (kdt - timedelta(minutes=buffer_mins)).isoformat()

    row = conn.execute("""
        SELECT o.ts_utc
        FROM odds_snapshots o
        WHERE o.game_id = ?
          AND o.book = ?
          AND o.market_type = 'total'
          AND o.selection IN ('over','under')
          AND datetime(o.ts_utc) <= datetime(?)
        ORDER BY datetime(o.ts_utc) DESC
        LIMIT 1
    """, (game_id, book, cutoff)).fetchone()

    return row[0] if row else None

def get_total_line_and_odds_at_ts(conn, game_id: str, book: str, ts_utc: str) -> dict | None:
    """
    Fetch total line + over/under odds at a specific snapshot timestamp.
    Returns dict: {'line': float, 'over': int, 'under': int}
    """
    rows = conn.execute("""
        SELECT selection, line, american_odds
        FROM odds_snapshots
        WHERE game_id = ?
          AND book = ?
          AND market_type = 'total'
          AND selection IN ('over','under')
          AND datetime(ts_utc) = datetime(?)
    """, (game_id, book, ts_utc)).fetchall()

    if not rows:
        return None

    out = {"line": None, "over": None, "under": None}
    for r in rows:
        sel = (r["selection"] if isinstance(r, dict) else r[0]).lower()
        line = (r["line"] if isinstance(r, dict) else r[1])
        odds = (r["american_odds"] if isinstance(r, dict) else r[2])
        if line is not None:
            out["line"] = float(line)
        if sel == "over":
            out["over"] = int(odds)
        elif sel == "under":
            out["under"] = int(odds)

    # Require a line and at least the side we’re going to bet
    return out if out["line"] is not None else None


BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "betbot.sqlite"

DEFAULT_SIGMA = 14.0
DEFAULT_BIAS = 0.0
MIN_EV = 0.02


def american_to_decimal(american: int) -> float:
    if american > 0:
        return 1.0 + american / 100.0
    return 1.0 + 100.0 / abs(american)


def expected_value(p_win: float, american: int) -> float:
    dec = american_to_decimal(american)
    return p_win * (dec - 1.0) - (1.0 - p_win)


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def prob_over(line: float, mu: float, sigma: float) -> float:
    z = (line - mu) / sigma
    return 1.0 - normal_cdf(z)


def prob_under(line: float, mu: float, sigma: float) -> float:
    return 1.0 - prob_over(line, mu, sigma)


def load_param(conn, key: str, default: float) -> float:
    row = conn.execute("SELECT value FROM model_params WHERE key=?", (key,)).fetchone()
    if not row or row[0] is None:
        return default
    return float(row[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=3)
    ap.add_argument("--bet-lag-mins", type=int, default=30)
    ap.add_argument("--model-version", required=True)
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)

    bias_global = load_param(conn, "bias_total", DEFAULT_BIAS)
    sigma_global = load_param(conn, "sigma_total", DEFAULT_SIGMA)

    created = datetime.now(timezone.utc).isoformat()
    inserted = 0

    rows = conn.execute("""
        WITH snaps AS (
          SELECT
            o.game_id,
            o.book,
            o.selection,
            o.line,
            o.american_odds,
            o.ts_utc,
            g.kickoff_utc,
            g.home_team,
            g.away_team
          FROM odds_snapshots o
          JOIN games g ON g.game_id = o.game_id
          WHERE o.market_type='total'
            AND datetime(g.kickoff_utc) <= datetime('now')
            AND datetime(g.kickoff_utc) >= datetime('now', ?)
            AND datetime(o.ts_utc) <= datetime(g.kickoff_utc, ?)
        ),
        latest AS (
          SELECT
            game_id,
            book,
            selection,
            MAX(datetime(ts_utc)) AS ts_utc
          FROM snaps
          GROUP BY game_id, book, selection
        )
        SELECT
          s.game_id,
          s.book,
          s.selection,
          s.line,
          s.american_odds,
          s.ts_utc,
          s.kickoff_utc,
          s.home_team,
          s.away_team
        FROM snaps s
        JOIN latest l
          ON s.game_id=l.game_id
         AND s.book=l.book
         AND s.selection=l.selection
         AND datetime(s.ts_utc)=l.ts_utc
        ORDER BY s.game_id, s.book
    """, (f"-{args.days_back} days", f"-{args.bet_lag_mins} minutes")).fetchall()

    by_game_book = {}
    for r in rows:
        game_id, book, sel, line, odds, ts, kickoff, home, away = r
        key = (game_id, book)
        by_game_book.setdefault(key, {
            "game_id": game_id,
            "book": book,
            "kickoff": kickoff,
            "matchup": f"{away} @ {home}",
            "ts": ts,
            "over": None,
            "under": None
        })
        by_game_book[key][sel] = {"line": float(line), "odds": int(odds)}

    best_per_game = {}

    for (game_id, book), g in by_game_book.items():
        if not g["over"] or not g["under"]:
            continue

        bias = load_param(conn, f"bias_total__{book}", bias_global)
        sigma = load_param(conn, f"sigma_total__{book}", sigma_global)

        line = g["over"]["line"]
        mu = line + bias

        p_over = prob_over(line, mu, sigma)
        p_under = prob_under(line, mu, sigma)

        ev_over = expected_value(p_over, g["over"]["odds"])
        ev_under = expected_value(p_under, g["under"]["odds"])

        if ev_over >= ev_under:
            sel = "over"
            odds = g["over"]["odds"]
            pwin = p_over
            ev = ev_over
        else:
            sel = "under"
            odds = g["under"]["odds"]
            pwin = p_under
            ev = ev_under

        if ev < MIN_EV:
            continue

        cand = {
            "game_id": g["game_id"],
            "kickoff": g["kickoff"],
            "matchup": g["matchup"],
            "book": book,
            "selection": sel,
            "line": line,
            "odds": odds,
            "ts": g["ts"],
            "mu": mu,
            "sigma": sigma,
            "pwin": pwin,
            "ev": ev
        }

        prev = best_per_game.get(game_id)
        if prev is None or cand["ev"] > prev["ev"]:
            best_per_game[game_id] = cand

    for p in best_per_game.values():
        cur = conn.execute("""
            INSERT OR IGNORE INTO picks (
              created_utc, game_id, kickoff_utc, book,
              market_type, selection, line, american_odds, snapshot_ts_utc,
              mu, sigma, p_win, ev, model_version
            ) VALUES (
              ?, ?, ?, ?,
              'total', ?, ?, ?, ?,
              ?, ?, ?, ?, ?
            )
        """, (
            created,
            p["game_id"],
            p["kickoff"],
            p["book"],
            p["selection"],
            p["line"],
            p["odds"],
            p["ts"],
            p["mu"],
            p["sigma"],
            p["pwin"],
            p["ev"],
            args.model_version
        ))
        inserted += cur.rowcount

    conn.commit()
    conn.close()

    print(f"Inserted {inserted} historical picks.")
    print(f"Model version: {args.model_version}")


if __name__ == "__main__":
    main()

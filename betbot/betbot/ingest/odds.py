import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def http_get_json(url: str) -> object:
    req = Request(url, headers={"User-Agent": "betbot/1.0"})
    with urlopen(req, timeout=30) as resp:
        data = resp.read().decode("utf-8")
    return json.loads(data)


def american_to_decimal(american: int) -> float:
    a = int(american)
    if a > 0:
        return 1.0 + (a / 100.0)
    return 1.0 + (100.0 / abs(a))


def ensure_tables(conn: sqlite3.Connection) -> None:
    # games: match your current DB schema (stadium_id nullable)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            stadium_id TEXT,
            league TEXT,
            updated_utc TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS odds_snapshots (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            ts_utc TEXT NOT NULL,
            book TEXT NOT NULL,
            market_type TEXT NOT NULL,
            selection TEXT NOT NULL,
            line REAL,
            american_odds INTEGER,
            decimal_odds REAL
        )
    """)

    # Helpful indexes
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_ts ON odds_snapshots(ts_utc)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_game ON odds_snapshots(game_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_odds_book_market ON odds_snapshots(book, market_type)")


def normalize_team(name: str) -> str:
    return " ".join((name or "").strip().split())


def _parse_iso(ts: str) -> datetime:
    t = (ts or "").replace("Z", "+00:00")
    return datetime.fromisoformat(t)


def match_event_to_game_id(conn: sqlite3.Connection, kickoff_utc: str, home_team: str, away_team: str) -> str | None:
    home = normalize_team(home_team)
    away = normalize_team(away_team)
    row = conn.execute("""
        SELECT game_id
        FROM games
        WHERE kickoff_utc = ?
          AND home_team  = ?
          AND away_team  = ?
        LIMIT 1
    """, (kickoff_utc, home, away)).fetchone()
    return row[0] if row else None


def deterministic_game_id(kickoff_utc: str, away_team: str, home_team: str) -> str:
    away = normalize_team(away_team)
    home = normalize_team(home_team)
    return f"{kickoff_utc}|{away}@{home}"


def load_games(conn: sqlite3.Connection, events: list[dict], *, days_back: int, days_forward: int) -> int:
    """
    Upsert games into DB from the events list.
    Critical behavior: REUSE existing game_id if kickoff+teams already exist (prevents duplicates).
    """
    now = datetime.now(timezone.utc)
    lo = now - timedelta(days=days_back)
    hi = now + timedelta(days=days_forward)

    upserts = 0
    updated = now_utc_iso()

    for e in events:
        kickoff = e.get("commence_time") or e.get("kickoff_utc") or e.get("start_time")
        home_team = e.get("home_team")
        away_team = e.get("away_team")
        if not kickoff or not home_team or not away_team:
            continue

        try:
            kdt = _parse_iso(kickoff)
        except Exception:
            continue

        if kdt < lo or kdt > hi:
            continue

        kickoff_utc = kickoff.replace("+00:00", "Z")
        home = normalize_team(home_team)
        away = normalize_team(away_team)
        league = e.get("sport_key") or e.get("league")

        # Reuse existing ID if present; otherwise fall back to deterministic
        existing_id = match_event_to_game_id(conn, kickoff_utc, home, away)
        game_id = existing_id if existing_id else deterministic_game_id(kickoff_utc, away, home)

        conn.execute("""
            INSERT INTO games (game_id, kickoff_utc, home_team, away_team, league, updated_utc)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id) DO UPDATE SET
              kickoff_utc = excluded.kickoff_utc,
              home_team   = excluded.home_team,
              away_team   = excluded.away_team,
              league      = excluded.league,
              updated_utc = excluded.updated_utc
        """, (game_id, kickoff_utc, home, away, league, updated))
        upserts += 1

    return upserts


def ingest(*, books: list[str], days_back: int, days_forward: int) -> tuple[int, int, str]:
    conn = sqlite3.connect(DB_PATH)
    ensure_tables(conn)

    ODDS_API_KEY = os.getenv("ODDS_API_KEY", "").strip()
    ODDS_API_BASE = os.getenv("ODDS_API_BASE", "https://api.the-odds-api.com/v4").strip()
    SPORT_KEY = os.getenv("ODDS_SPORT_KEY", "americanfootball_nfl").strip()

    if not ODDS_API_KEY:
        raise SystemExit("Missing ODDS_API_KEY env var. Set it and re-run.")

    params = {
        "apiKey": ODDS_API_KEY,
        "regions": "us",
        "markets": "totals,spreads",
        "oddsFormat": "american",
        "bookmakers": ",".join(books),
    }
    url = f"{ODDS_API_BASE}/sports/{SPORT_KEY}/odds/?" + urlencode(params)
    data = http_get_json(url)

    if not isinstance(data, list):
        raise SystemExit(f"Unexpected response shape (expected list), got: {type(data)}")

    events = data

    # Upsert games first (reusing IDs when possible)
    _ = load_games(conn, events, days_back=days_back, days_forward=days_forward)

    snapshot_ts = now_utc_iso()
    inserted = 0
    matched = 0

    now = datetime.now(timezone.utc)
    lo = now - timedelta(days=days_back)
    hi = now + timedelta(days=days_forward)

    for e in events:
        kickoff = e.get("commence_time")
        home_team = e.get("home_team")
        away_team = e.get("away_team")
        if not kickoff or not home_team or not away_team:
            continue

        kickoff_utc = kickoff.replace("+00:00", "Z")
        home = normalize_team(home_team)
        away = normalize_team(away_team)

        try:
            kdt = _parse_iso(kickoff_utc)
        except Exception:
            continue

        if kdt < lo or kdt > hi:
            continue

        # IMPORTANT: use existing game_id if it exists
        existing_id = match_event_to_game_id(conn, kickoff_utc, home, away)
        game_id = existing_id if existing_id else deterministic_game_id(kickoff_utc, away, home)

        bookmakers = e.get("bookmakers") or []
        if not bookmakers:
            continue

        matched += 1

        for bm in bookmakers:
            book = (bm.get("key") or bm.get("title") or "").strip().lower()
            if not book:
                continue

            markets = bm.get("markets") or []
            for m in markets:
                mk = (m.get("key") or "").strip().lower()
                if mk == "totals":
                    market_type = "total"
                elif mk == "spreads":
                    market_type = "spread"
                else:
                    continue

                outcomes = m.get("outcomes") or []
                for o in outcomes:
                    name = (o.get("name") or "").strip().lower()
                    price = o.get("price")
                    point = o.get("point")
                    if price is None:
                        continue

                    if market_type == "total":
                        if name not in ("over", "under"):
                            continue
                        selection = name
                        line = float(point) if point is not None else None
                    else:
                        # spread outcomes usually are the team names
                        raw = o.get("name", "")
                        if normalize_team(raw) == home:
                            selection = "home"
                        elif normalize_team(raw) == away:
                            selection = "away"
                        else:
                            continue
                        line = float(point) if point is not None else None

                    american = int(price)
                    dec = american_to_decimal(american)

                    conn.execute("""
                        INSERT INTO odds_snapshots (
                            game_id, ts_utc, book, market_type, selection,
                            line, american_odds, decimal_odds
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (game_id, snapshot_ts, book, market_type, selection, line, american, dec))
                    inserted += 1

    conn.commit()
    conn.close()
    return matched, inserted, snapshot_ts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", default="draftkings,fanduel,betmgm", help="Comma-separated list of books")
    ap.add_argument("--days-back", type=int, default=7)
    ap.add_argument("--days-forward", type=int, default=14)
    args = ap.parse_args()

    books = [b.strip().lower() for b in args.books.split(",") if b.strip()]
    print(f"Books requested: {books}")

    matched, inserted, snap = ingest(books=books, days_back=args.days_back, days_forward=args.days_forward)
    print(f"Matched events (windowed): {matched}")
    print(f"Inserted odds rows: {inserted}")
    print(f"Snapshot ts_utc: {snap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

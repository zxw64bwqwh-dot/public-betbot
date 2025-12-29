import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DB_PATH = Path(r"C:\betbot\data\betbot.sqlite")

ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"


# ---------- small utilities ----------
def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def iso_to_utc_z(ts: str) -> str:
    """
    ESPN typically returns ISO with timezone offset, e.g. "2025-01-05T20:20Z" or "...-05:00"
    Normalize to '...Z' form in UTC.
    """
    if not ts:
        return ""
    t = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(t)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_team(name: str) -> str:
    return " ".join((name or "").strip().split())


def http_get_json(url: str, timeout: int = 30) -> object:
    req = Request(url, headers={"User-Agent": "betbot/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def ensure_tables(conn: sqlite3.Connection) -> None:
    """
    Ensure scores table exists. Games table is assumed to exist already in your project,
    but we will upsert into it using whatever columns exist.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scores (
            game_id TEXT PRIMARY KEY,
            home_score INTEGER,
            away_score INTEGER,
            total_score INTEGER,
            completed INTEGER,
            updated_utc TEXT
        )
    """)


def get_games_columns(conn: sqlite3.Connection) -> set[str]:
    cols = set()
    for row in conn.execute("PRAGMA table_info(games)"):
        # row: (cid, name, type, notnull, dflt_value, pk)
        cols.add(row[1])
    return cols


def upsert_game(conn: sqlite3.Connection, *, game_id: str, kickoff_utc: str, home: str, away: str, league: str) -> None:
    """
    Upsert into games, adapting to the actual schema present.
    Required columns we assume exist: game_id, kickoff_utc, home_team, away_team
    Optional columns we fill if present: league, stadium_id, updated_utc
    """
    cols = get_games_columns(conn)

    payload = {
        "game_id": game_id,
        "kickoff_utc": kickoff_utc,
        "home_team": home,
        "away_team": away,
    }

    if "league" in cols:
        payload["league"] = league
    if "stadium_id" in cols:
        payload["stadium_id"] = None
    if "updated_utc" in cols:
        payload["updated_utc"] = now_utc_iso()

    columns = list(payload.keys())
    placeholders = ",".join(["?"] * len(columns))

    # conflict target: game_id (your games table uses game_id PK)
    set_clause = ",".join([f"{c}=excluded.{c}" for c in columns if c != "game_id"])

    sql = f"""
        INSERT INTO games ({",".join(columns)})
        VALUES ({placeholders})
        ON CONFLICT(game_id) DO UPDATE SET
          {set_clause}
    """
    conn.execute(sql, [payload[c] for c in columns])


def upsert_score(conn: sqlite3.Connection, *, game_id: str, home_score: int, away_score: int, completed: int) -> None:
    total = (home_score or 0) + (away_score or 0)
    conn.execute("""
        INSERT INTO scores (game_id, home_score, away_score, total_score, completed, updated_utc)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(game_id) DO UPDATE SET
          home_score=excluded.home_score,
          away_score=excluded.away_score,
          total_score=excluded.total_score,
          completed=excluded.completed,
          updated_utc=excluded.updated_utc
    """, (game_id, home_score, away_score, total, completed, now_utc_iso()))


def canonical_game_id(kickoff_utc: str, away: str, home: str) -> str:
    """
    Canonical deterministic id for ESPN backfill games.
    This may differ from your older hashed ids, but that's okay because we also upsert the games row.
    """
    return f"{kickoff_utc}|{normalize_team(away)}@{normalize_team(home)}"


def fetch_scoreboard_range(start_yyyymmdd: str, end_yyyymmdd: str, limit: int = 1000) -> dict:
    # ESPN supports ranges using dates=YYYYMMDD-YYYYMMDD (commonly used across sports)
    params = {"dates": f"{start_yyyymmdd}-{end_yyyymmdd}", "limit": str(limit)}
    url = ESPN_SCOREBOARD + "?" + urlencode(params)
    data = http_get_json(url)
    if not isinstance(data, dict):
        raise SystemExit(f"Unexpected ESPN response (expected dict), got {type(data)}")
    return data


def yyyymmdd(dt: datetime) -> str:
    return dt.strftime("%Y%m%d")


def ingest_backfill(*, days_back: int, chunk_days: int, dry_run: bool) -> tuple[int, int]:
    """
    Backfill completed games/scores for last `days_back` days in chunks.
    Returns: (games_upserted, scores_upserted)
    """
    conn = sqlite3.connect(str(DB_PATH))
    ensure_tables(conn)

    end = datetime.now(timezone.utc).date()
    start = (datetime.now(timezone.utc) - timedelta(days=days_back)).date()

    games_upserts = 0
    scores_upserts = 0

    cur = start
    while cur <= end:
        chunk_end = min(end, cur + timedelta(days=chunk_days - 1))

        data = fetch_scoreboard_range(yyyymmdd(datetime.combine(cur, datetime.min.time(), tzinfo=timezone.utc)),
                                      yyyymmdd(datetime.combine(chunk_end, datetime.min.time(), tzinfo=timezone.utc)))

        events = data.get("events") or []
        for ev in events:
            competitions = ev.get("competitions") or []
            if not competitions:
                continue
            comp = competitions[0]

            kickoff_raw = comp.get("date") or ev.get("date")
            kickoff_utc = iso_to_utc_z(kickoff_raw)

            competitors = comp.get("competitors") or []
            if len(competitors) != 2:
                continue

            home_team = None
            away_team = None
            home_score = None
            away_score = None

            for c in competitors:
                side = (c.get("homeAway") or "").lower()
                team = c.get("team") or {}
                team_name = normalize_team(team.get("displayName") or team.get("name") or "")
                score = c.get("score")

                try:
                    score_i = int(score) if score is not None else None
                except Exception:
                    score_i = None

                if side == "home":
                    home_team = team_name
                    home_score = score_i
                elif side == "away":
                    away_team = team_name
                    away_score = score_i

            if not home_team or not away_team or not kickoff_utc:
                continue

            # completed?
            status = comp.get("status") or {}
            stype = (status.get("type") or {})
            completed = 1 if stype.get("completed") is True else 0

            # Only write completed games into scores (this is for history)
            if completed != 1 or home_score is None or away_score is None:
                continue

            gid = canonical_game_id(kickoff_utc, away_team, home_team)

            if not dry_run:
                upsert_game(conn, game_id=gid, kickoff_utc=kickoff_utc, home=home_team, away=away_team, league="nfl")
                upsert_score(conn, game_id=gid, home_score=home_score, away_score=away_score, completed=1)

            games_upserts += 1
            scores_upserts += 1

        cur = chunk_end + timedelta(days=1)

    if not dry_run:
        conn.commit()
    conn.close()
    return games_upserts, scores_upserts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days-back", type=int, default=365, help="How far back to backfill completed scores")
    ap.add_argument("--chunk-days", type=int, default=7, help="Request chunk size (days per ESPN call)")
    ap.add_argument("--dry-run", action="store_true", help="Fetch/parse but do not write to DB")
    args = ap.parse_args()

    g, s = ingest_backfill(days_back=args.days_back, chunk_days=args.chunk_days, dry_run=args.dry_run)
    mode = "DRY RUN" if args.dry_run else "WRITE"
    print(f"[{mode}] backfill complete. games_upserted={g} scores_upserted={s}")
    print(f"DB: {DB_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS stadiums (
  stadium_id TEXT PRIMARY KEY,
  stadium_name TEXT NOT NULL,
  team_abbr TEXT,
  city TEXT,
  state TEXT,
  latitude REAL NOT NULL,
  longitude REAL NOT NULL,
  is_dome INTEGER NOT NULL DEFAULT 0,
  is_retractable INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS games (
  game_id TEXT PRIMARY KEY,
  kickoff_utc TEXT NOT NULL,
  home_team TEXT NOT NULL,
  away_team TEXT NOT NULL,
  stadium_id TEXT
);

CREATE TABLE IF NOT EXISTS odds_snapshots (
  snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id TEXT NOT NULL,
  ts_utc TEXT NOT NULL,
  book TEXT NOT NULL,
  market_type TEXT NOT NULL,
  selection TEXT NOT NULL,
  line REAL,
  american_odds INTEGER NOT NULL,
  decimal_odds REAL NOT NULL
);

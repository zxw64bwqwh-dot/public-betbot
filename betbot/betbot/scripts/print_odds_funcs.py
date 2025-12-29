from pathlib import Path

p = Path(r"C:\betbot\betbot\ingest\odds.py")

src = p.read_text(encoding="utf-8-sig").splitlines()

targets = (
    "def load_games",
    "def match_event_to_game_id",
    "def normalize_team",
)

printing = False

for line in src:
    if any(line.startswith(t) for t in targets):
        printing = True

    if printing:
        print(line)

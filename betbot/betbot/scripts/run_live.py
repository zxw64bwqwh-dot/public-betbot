import subprocess
import sys


def run(cmd: list[str]) -> None:
    print("\n==>", " ".join(cmd))
    subprocess.check_call(cmd)


def main() -> int:
    # 0) Ingest odds snapshots FIRST (or recommender will see stale data and duplicate)
    run([sys.executable, "ingest/odds.py", "--books", "draftkings,fanduel,betmgm"])

    # 1) Show odds snapshot status (diagnostic)
    run([sys.executable, "scripts/odds_status.py"])

    # 2) Recommend picks (writes to picks; duplicates ignored)
    run([sys.executable, "model/recommend_totals.py"])

    # 3) Capture close totals (keeps close table fresh)
    run([sys.executable, "scripts/capture_close_totals.py", "--days-back", "3", "--days-forward", "7"])

    # 4) CLV report (your existing behavior)
    run([sys.executable, "scripts/clv_report.py", "--model-version", "totals_v2_best_execution", "--days-back", "30"])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

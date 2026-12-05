"""CLI + pipeline – owner: Nicolas.

python harness/run.py --mission missions/uc1_sales_kpis.yaml [--limit 5] [--model <id>]

load + profile + checks -> EXPLORE -> per item: SOLVE <-> compute -> CRITIC -> merge -> results.json
"""
import argparse


def run(mission_path: str, limit: int | None = None, model: str | None = None) -> str:
    """Run the full pipeline for one mission, write runs/<run_id>/*.json, update runs/index.json.
    Returns run_id."""
    raise NotImplementedError


def main() -> None:
    p = argparse.ArgumentParser(description="beeyondminds agent harness")
    p.add_argument("--mission", required=True, help="path to missions/<name>.yaml")
    p.add_argument("--limit", type=int, default=None, help="max items per task (for development)")
    p.add_argument("--model", default=None, help="override LLM_MODEL")
    a = p.parse_args()
    print(run(a.mission, a.limit, a.model))


if __name__ == "__main__":
    main()

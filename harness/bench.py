"""Deterministic + optional live LLM benchmark for the beeyondminds harness – owner: Nicolas.

Usage:
  python harness/bench.py                                   # fast offline benchmark (0 tokens)
  python harness/bench.py --live --mission missions/demo_expense_audit.yaml --limit 3
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent
MISSIONS_DIR = REPO_ROOT / "missions"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import data_tools  # noqa: E402
import run as harness_run  # noqa: E402
import store  # noqa: E402


def bench_datasets() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for mf in sorted(MISSIONS_DIR.glob("*.yaml")):
        if mf.name.startswith("_"):
            continue
        mission = yaml.safe_load(mf.read_text(encoding="utf-8")) or {}
        data_dir = REPO_ROOT / str(mission.get("data_dir") or "")
        if not data_dir.is_dir():
            continue

        t0 = time.perf_counter()
        ds = data_tools.load(str(data_dir))
        t_load = (time.perf_counter() - t0) * 1000

        t1 = time.perf_counter()
        data_tools.profile(ds)
        t_prof = (time.perf_counter() - t1) * 1000

        t2 = time.perf_counter()
        traps = data_tools.run_checks(ds, mission)
        t_chk = (time.perf_counter() - t2) * 1000

        total_rows = sum(len(df) for df in ds.tables.values())
        trap_counts = dict(Counter(str(t.get("type", "")) for t in traps))

        # Benchmark sandbox compute() on first table
        t_comp = 0.0
        comp_ok = True
        if ds.tables:
            first_tbl = next(iter(ds.tables))
            t3 = time.perf_counter()
            out = data_tools.compute(ds, f"result = int(len(t['{first_tbl}']))")
            t_comp = (time.perf_counter() - t3) * 1000
            comp_ok = "result" in out

        rows.append(
            {
                "mission": mission.get("name", mf.stem),
                "tables": len(ds.tables),
                "texts": len(ds.texts),
                "rows": total_rows,
                "load_ms": round(t_load, 1),
                "profile_ms": round(t_prof, 1),
                "checks_ms": round(t_chk, 1),
                "compute_ms": round(t_comp, 1),
                "compute_ok": comp_ok,
                "traps": len(traps),
                "trap_types": trap_counts,
            }
        )
    return rows


def bench_store() -> dict[str, float]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="bm_bench_"))
    old_env = os.environ.get("HARNESS_DB_PATH")
    os.environ["HARNESS_DB_PATH"] = str(tmp_dir / "bench.db")
    try:
        store.init_db()
        t0 = time.perf_counter()
        ids: list[str] = []
        for i in range(20):
            p = store.save_preset(
                {"name": f"Preset {i}", "url": "http://localhost:8080/v1", "model": "m", "mode": "local"}
            )
            ids.append(p["id"])
        write_ms = ((time.perf_counter() - t0) * 1000) / 20

        t1 = time.perf_counter()
        for _ in range(100):
            store.list_presets()
        read_ms = ((time.perf_counter() - t1) * 1000) / 100
        return {"sqlite_write_avg_ms": round(write_ms, 2), "sqlite_read_avg_ms": round(read_ms, 2)}
    finally:
        if old_env is None:
            os.environ.pop("HARNESS_DB_PATH", None)
        else:
            os.environ["HARNESS_DB_PATH"] = old_env
        shutil.rmtree(tmp_dir, ignore_errors=True)


def bench_live(mission_path: str, limit: int, models: list[str]) -> list[dict[str, Any]]:
    results_out: list[dict[str, Any]] = []
    targets = models or [None]
    for m in targets:
        t0 = time.perf_counter()
        run_id = harness_run.run(mission_path=mission_path, limit=limit, model=m)
        elapsed_s = round(time.perf_counter() - t0, 2)
        res = json.loads((REPO_ROOT / "runs" / run_id / "results.json").read_text(encoding="utf-8"))
        summary = res.get("summary") or {}
        results_out.append(
            {
                "model": m or "env-default",
                "run_id": run_id,
                "elapsed_s": elapsed_s,
                "items": summary.get("items", 0),
                "verified": summary.get("verified", 0),
                "uncertain": summary.get("uncertain", 0),
                "escalated": summary.get("escalated", 0),
                "traps": summary.get("traps_found", 0),
                "tokens": summary.get("tokens", 0),
                "cost_usd": summary.get("cost_usd", 0.0),
            }
        )
    return results_out


def main() -> None:
    p = argparse.ArgumentParser(description="Benchmark beeyondminds harness")
    p.add_argument("--live", action="store_true", help="Also run a live LLM benchmark (consumes tokens)")
    p.add_argument("--mission", default="missions/demo_expense_audit.yaml")
    p.add_argument("--limit", type=int, default=3)
    p.add_argument("--models", default="", help="Comma-separated model IDs for --live")
    p.add_argument("--json", action="store_true", help="Output raw JSON")
    a = p.parse_args()

    ds_res = bench_datasets()
    st_res = bench_store()
    live_res = (
        bench_live(a.mission, a.limit, [x.strip() for x in a.models.split(",") if x.strip()])
        if a.live
        else []
    )

    report = {"datasets": ds_res, "store": st_res, "live": live_res}
    if a.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    print("=== OFFLINE HARNESS BENCHMARK (0 tokens) ===")
    print(f"{'Mission':<22} {'Rows':>6} {'Load':>7} {'Prof':>7} {'Checks':>8} {'Comp':>7} {'Traps':>6}")
    for r in ds_res:
        print(
            f"{r['mission']:<22} {r['rows']:>6} "
            f"{r['load_ms']:>5.1f}ms {r['profile_ms']:>5.1f}ms "
            f"{r['checks_ms']:>6.1f}ms {r['compute_ms']:>5.1f}ms {r['traps']:>6}"
        )
    print(
        f"\nSQLite Store (WAL): write={st_res['sqlite_write_avg_ms']}ms/op · read={st_res['sqlite_read_avg_ms']}ms/op"
    )
    if live_res:
        print("\n=== LIVE LLM BENCHMARK ===")
        for lr in live_res:
            print(
                f"{lr['model']} | {lr['elapsed_s']}s | items={lr['items']} "
                f"(V:{lr['verified']} U:{lr['uncertain']} E:{lr['escalated']}) | "
                f"tokens={lr['tokens']} | cost=${lr['cost_usd']:.5f}"
            )


if __name__ == "__main__":
    main()

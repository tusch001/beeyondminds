"""CLI + pipeline – owner: Nicolas.

python harness/run.py --mission missions/uc1_sales_kpis.yaml [--limit 5] [--model <id>]

load + profile + checks -> EXPLORE -> per item: SOLVE <-> compute -> CRITIC -> guardrails + merge -> results.json
"""
from __future__ import annotations

import argparse
import csv
import inspect
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent
RUNS_DIR = REPO_ROOT / "runs"
PROMPTS_DIR = HARNESS_DIR / "prompts"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import data_tools  # noqa: E402
import llm  # noqa: E402

MAX_COMPUTE_ROUNDS = 3
STATUS_ORDER = {"verified": 0, "uncertain": 1, "escalated": 2}

# Deterministic post-guardrail regexes (topic-agnostic PII detection).
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?\d{4}){3,5}(?:\s?\d{1,4})?\b")),
    ("phone", re.compile(r"(?:\+\d{1,3}[\s.-]?)?\(?\d{2,4}\)?[\s.-]\d{3,4}[\s.-]?\d{3,6}")),
]


# ---------------------------------------------------------------------------
# Helpers: paths, JSON I/O, prompt templating
# ---------------------------------------------------------------------------


def _resolve_path(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute() or p.exists():
        return p
    candidate = REPO_ROOT / p
    return candidate if candidate.exists() else p


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _fill_template(template: str, values: dict[str, str]) -> str:
    out = template
    for key, val in values.items():
        out = out.replace(f"{{{{{key}}}}}", val)
    return out


def _as_list_of_str(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value)]


def _dedup_str(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _stricter_status(*statuses: str | None) -> str:
    best = "verified"
    for s in statuses:
        norm = (s or "").strip().lower()
        if norm in STATUS_ORDER and STATUS_ORDER[norm] > STATUS_ORDER[best]:
            best = norm
    return best


def _call_with_optional_prior(fn: Any, *args: Any, prior_results: list[dict[str, Any]] | None) -> Any:
    """Call data_tools.context/compute with prior_results if supported, else fall back cleanly."""
    sig = inspect.signature(fn)
    if "prior_results" in sig.parameters:
        return fn(*args, prior_results=prior_results)
    return fn(*args)


# ---------------------------------------------------------------------------
# Mission & prompt building
# ---------------------------------------------------------------------------


def _load_mission(mission_path: str) -> dict[str, Any]:
    path = _resolve_path(mission_path)
    if not path.exists():
        raise FileNotFoundError(f"Mission file not found: {mission_path}")
    mission = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(mission, dict):
        raise ValueError(f"Invalid mission YAML: {path}")
    for req in ("name", "data_dir", "goal"):
        if not mission.get(req):
            raise ValueError(f"Mission {path} missing required field '{req}'")
    return mission


def _resolve_tasks(mission: dict[str, Any], ds: data_tools.Dataset, data_dir: Path) -> list[dict[str, Any]]:
    raw_tasks: list[dict[str, Any]] = []
    mission_items = mission.get("items") or {}

    if mission.get("tasks"):
        raw_tasks = list(mission["tasks"])
    elif mission.get("tasks_file"):
        tf_name = str(mission["tasks_file"])
        if tf_name in ds.tables:
            raw_tasks = ds.tables[tf_name].to_dict(orient="records")
        else:
            tf_path = data_dir / tf_name
            if not tf_path.exists():
                raise FileNotFoundError(f"tasks_file not found: {tf_path}")
            with tf_path.open("r", encoding="utf-8-sig", newline="") as fh:
                raw_tasks = list(csv.DictReader(fh))
    else:
        raw_tasks = [{"id": "T1", "task": mission["goal"], "acceptance_criteria": ""}]

    normalized: list[dict[str, Any]] = []
    for idx, t in enumerate(raw_tasks, start=1):
        tid = str(t.get("id") or t.get("task_id") or f"T{idx}").strip()
        item_cfg = t.get("items") or (mission_items.get(tid) if isinstance(mission_items, dict) else None)
        entry: dict[str, Any] = {
            "id": tid,
            "task_id": tid,
            "task": str(t.get("task") or "").strip(),
            "acceptance_criteria": str(t.get("acceptance_criteria") or "").strip(),
        }
        if item_cfg:
            entry["items"] = item_cfg
        normalized.append(entry)
    return normalized


def _build_system_prompt(mission: dict[str, Any], knowledge: str) -> str:
    rules_tpl = (HARNESS_DIR / "rules.md").read_text(encoding="utf-8")

    scope = mission.get("scope") or {}
    mission_lines = [f"Name: {mission['name']}", f"Goal: {mission['goal']}"]
    if scope.get("in"):
        mission_lines.append("In scope: " + ", ".join(str(x) for x in scope["in"]))
    if scope.get("out"):
        mission_lines.append("Out of scope: " + ", ".join(str(x) for x in scope["out"]))

    extra_rules = mission.get("rules") or []
    if extra_rules:
        mission_rules_str = "\n".join(
            f"{i}. {rule}" for i, rule in enumerate(extra_rules, start=8)
        )
    else:
        mission_rules_str = ""

    return _fill_template(
        rules_tpl,
        {
            "mission": "\n".join(mission_lines),
            "knowledge": knowledge.strip() or "None.",
            "mission_rules": mission_rules_str,
        },
    )


def _compact_explore(explore: dict[str, Any]) -> str:
    """Compact summary of explore output to keep prompts small for 7-14B models."""
    compact = {
        "definitions": explore.get("definitions", [])[:20],
        "conflicts": explore.get("conflicts", [])[:15],
        "questions": explore.get("questions", [])[:10],
    }
    return json.dumps(compact, ensure_ascii=False, indent=2)


def _format_task_text(task: dict[str, Any]) -> str:
    text = f"[{task['id']}] {task['task']}"
    if task.get("acceptance_criteria"):
        text += f"\nAcceptance criteria: {task['acceptance_criteria']}"
    return text


def _extract_item_question(task: dict[str, Any], item: dict[str, Any]) -> str:
    for key in ("question", "task", "topic", "customer_complaint", "case_notes", "title", "description"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:300]
    return f"{task['task']} ({item.get('id', task['id'])})"


def _step_model(mission: dict[str, Any], step: str, cli_model: str | None) -> str | None:
    if cli_model:
        return cli_model
    models_cfg = mission.get("models") or {}
    if isinstance(models_cfg, dict) and models_cfg.get(step):
        return str(models_cfg[step])
    return None


# ---------------------------------------------------------------------------
# SOLVE + Compute Loop
# ---------------------------------------------------------------------------


def _normalize_compute_code(raw_compute: Any) -> str | None:
    if raw_compute is None:
        return None
    if isinstance(raw_compute, list):
        lines = [str(line) for line in raw_compute if str(line).strip()]
        return "\n".join(lines) if lines else None
    if isinstance(raw_compute, str):
        code = raw_compute.strip()
        if not code or code.lower() in {"null", "none"}:
            return None
        return code
    return None


def _table_columns_hint(ds: data_tools.Dataset) -> str:
    lines = [f"  {name}: {list(df.columns)}" for name, df in ds.tables.items()]
    return "Available tables & columns:\n" + "\n".join(lines)


def _solve_item(
    *,
    system_prompt: str,
    solve_tpl: str,
    explore_str: str,
    mission: dict[str, Any],
    ds: data_tools.Dataset,
    task: dict[str, Any],
    item: dict[str, Any],
    prior_results: list[dict[str, Any]],
    run_id: str,
    model: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    item_id = str(item.get("id") or task["id"])
    task_text = _format_task_text(task)

    context_str = _call_with_optional_prior(
        data_tools.context, ds, mission, item, prior_results=prior_results or None
    )
    # If data_tools.context() uses the 3-arg signature, append a compact prior summary here.
    if prior_results and "prior_results" not in inspect.signature(data_tools.context).parameters:
        brief_prior = [
            {
                "id": r.get("id"),
                "task_id": r.get("task_id"),
                "answer": str(r.get("answer", ""))[:200],
                "status": r.get("status"),
            }
            for r in prior_results[-30:]
        ]
        context_str += "\n\nPRIOR TASK RESULTS:\n" + json.dumps(brief_prior, ensure_ascii=False)

    item_json = json.dumps(item, ensure_ascii=False, indent=2)
    computations: list[dict[str, Any]] = []
    answer: dict[str, Any] = {}

    for round_idx in range(1, MAX_COMPUTE_ROUNDS + 2):
        round_context = context_str
        if round_idx > MAX_COMPUTE_ROUNDS:
            round_context += (
                "\n\nNOTE: Maximum computation rounds reached. "
                "Set \"compute\": null and give your best final answer now."
            )

        user_prompt = _fill_template(
            solve_tpl,
            {
                "task": task_text,
                "explore": explore_str,
                "item": item_json,
                "context": round_context,
                "item_id": item_id,
            },
        )
        answer = llm.chat(
            system_prompt,
            user_prompt,
            step="solve",
            run_id=run_id,
            model=model,
        )

        code = _normalize_compute_code(answer.get("compute"))
        if not code or round_idx > MAX_COMPUTE_ROUNDS:
            break

        comp_out = _call_with_optional_prior(
            data_tools.compute, ds, code, prior_results=prior_results or None
        )
        computations.append(
            {
                "item_id": item_id,
                "task_id": task["id"],
                "round": round_idx,
                "code": code,
                "output": comp_out,
            }
        )

        comp_block = (
            f"\n\nCOMPUTATION ROUND {round_idx}:\n"
            f"Code:\n{code}\n"
            f"Output:\n{json.dumps(comp_out, ensure_ascii=False, default=str)}"
        )
        if isinstance(comp_out, dict) and comp_out.get("error"):
            comp_block += "\n" + _table_columns_hint(ds)
        context_str += comp_block

    answer["id"] = item_id
    answer["task_id"] = task["id"]
    answer["_question"] = _extract_item_question(task, item)
    answer["_context_used"] = context_str
    return answer, computations


# ---------------------------------------------------------------------------
# CRITIC
# ---------------------------------------------------------------------------


def _critic_item(
    *,
    system_prompt: str,
    critic_tpl: str,
    explore_str: str,
    task: dict[str, Any],
    item: dict[str, Any],
    solve_answer: dict[str, Any],
    run_id: str,
    model: str | None,
) -> dict[str, Any]:
    item_id = str(solve_answer.get("id") or item.get("id") or task["id"])
    clean_answer = {k: v for k, v in solve_answer.items() if not k.startswith("_")}
    context_used = str(solve_answer.get("_context_used") or "")

    user_prompt = _fill_template(
        critic_tpl,
        {
            "task": _format_task_text(task),
            "explore": explore_str,
            "item": json.dumps(item, ensure_ascii=False, indent=2),
            "answer": json.dumps(clean_answer, ensure_ascii=False, indent=2),
            "context": context_used,
            "item_id": item_id,
        },
    )
    critic = llm.chat(
        system_prompt,
        user_prompt,
        step="critic",
        run_id=run_id,
        model=model,
    )
    critic["id"] = item_id
    critic["task_id"] = task["id"]
    return critic


# ---------------------------------------------------------------------------
# Deterministic Post-Guardrails & Merge
# ---------------------------------------------------------------------------


def _check_post_guardrails(
    item_result: dict[str, Any],
    ds: data_tools.Dataset,
    mission: dict[str, Any],
) -> tuple[str | None, list[str]]:
    """Deterministic Python checks on the final answer (PII leak + source grounding)."""
    guard_status: str | None = None
    warnings: list[str] = []

    checks_cfg = mission.get("checks") or {}
    pii_enabled = checks_cfg.get("pii", True) if isinstance(checks_cfg, dict) else True

    if pii_enabled:
        payload_text = json.dumps(
            {"answer": item_result.get("answer", ""), "details": item_result.get("details", {})},
            ensure_ascii=False,
        )
        for label, pattern in _PII_PATTERNS:
            hits = pattern.findall(payload_text)
            if hits:
                warnings.append(f"Guardrail: potential {label} PII detected in output ({len(hits)} match(es)).")
                guard_status = _stricter_status(guard_status, "escalated")

    # Source grounding: verify cited file names exist in loaded Dataset.
    known_files = set(ds.tables.keys()) | set(ds.texts.keys())
    unknown_files: list[str] = []
    for src in item_result.get("sources") or []:
        file_part = str(src).split("#", 1)[0].strip()
        if file_part and "." in file_part and file_part not in known_files:
            unknown_files.append(file_part)
    if unknown_files:
        warnings.append(
            "Guardrail: cited source file(s) not found in dataset: " + ", ".join(_dedup_str(unknown_files))
        )
        guard_status = _stricter_status(guard_status, "uncertain")

    return guard_status, warnings


def _derive_solve_status(solve: dict[str, Any]) -> str:
    explicit = str(solve.get("status") or "").strip().lower()
    if explicit in STATUS_ORDER:
        return explicit

    try:
        conf = float(solve.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5

    open_pts = _as_list_of_str(solve.get("open_points"))
    if conf < 0.5:
        return "escalated"
    if conf < 0.75 or open_pts:
        return "uncertain"
    return "verified"


def _merge_item(
    solve: dict[str, Any],
    critic: dict[str, Any] | None,
    ds: data_tools.Dataset,
    mission: dict[str, Any],
) -> dict[str, Any]:
    solve_status = _derive_solve_status(solve)
    critic_status: str | None = None
    rule_violations: list[str] = []

    if critic:
        raw_cs = str(critic.get("status") or "").strip().lower()
        critic_status = raw_cs if raw_cs in STATUS_ORDER else "uncertain"
        rule_violations = _as_list_of_str(critic.get("rule_violations"))
        if rule_violations:
            critic_status = "escalated"

    pro = _dedup_str(_as_list_of_str(solve.get("pro")) + _as_list_of_str(critic.get("pro") if critic else []))
    contra = _dedup_str(
        _as_list_of_str(solve.get("contra"))
        + _as_list_of_str(critic.get("contra") if critic else [])
        + [f"Rule violation: {rv}" for rv in rule_violations]
    )
    open_points = _dedup_str(
        _as_list_of_str(solve.get("open_points"))
        + _as_list_of_str(critic.get("open_points") if critic else [])
    )

    try:
        confidence = round(max(0.0, min(1.0, float(solve.get("confidence", 0.5)))), 2)
    except (TypeError, ValueError):
        confidence = 0.5

    details = solve.get("details")
    if not isinstance(details, dict):
        details = {"value": details} if details is not None else {}

    merged: dict[str, Any] = {
        "id": str(solve.get("id", "")),
        "task_id": str(solve.get("task_id", "")),
        "question": str(solve.get("_question") or solve.get("question") or ""),
        "answer": str(solve.get("answer", "")),
        "details": details,
        "status": _stricter_status(solve_status, critic_status),
        "confidence": confidence,
        "method": str(solve.get("method", "")),
        "sources": _dedup_str(_as_list_of_str(solve.get("sources"))),
        "pro": pro,
        "contra": contra,
        "open_points": open_points,
    }

    guard_status, guard_warnings = _check_post_guardrails(merged, ds, mission)
    if guard_warnings:
        merged["contra"] = _dedup_str(merged["contra"] + guard_warnings)
    if guard_status:
        merged["status"] = _stricter_status(merged["status"], guard_status)

    return merged


def _summarize_usage(run_dir: Path) -> tuple[int, float]:
    usage_path = run_dir / "usage.jsonl"
    if not usage_path.exists():
        return 0, 0.0
    total_tokens = 0
    total_cost = 0.0
    for line in usage_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            total_tokens += int(row.get("prompt_tokens", 0)) + int(row.get("completion_tokens", 0))
            total_cost += float(row.get("cost_usd", 0.0))
        except Exception:
            continue
    return total_tokens, round(total_cost, 6)


def _merge_traps(checks: list[dict[str, Any]], explore: dict[str, Any]) -> list[dict[str, Any]]:
    traps: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(t_type: str, where: str, desc: str, handling: str) -> None:
        key = (t_type, where, desc[:80])
        if key not in seen:
            seen.add(key)
            traps.append(
                {"type": t_type, "where": where, "description": desc, "handling": handling}
            )

    for c in checks:
        _add(
            str(c.get("type", "data_quality")),
            str(c.get("where", "")),
            str(c.get("description", "")),
            str(c.get("handling", "Flagged by automatic check.")),
        )

    for s in explore.get("suspicious") or []:
        if isinstance(s, dict):
            _add(
                "suspicious",
                str(s.get("where", "")),
                str(s.get("description", "")),
                "Flagged during EXPLORE step for human review.",
            )

    for conf in explore.get("conflicts") or []:
        if isinstance(conf, dict):
            srcs = ", ".join(_as_list_of_str(conf.get("sources")))
            _add(
                "contradiction",
                srcs or str(conf.get("topic", "")),
                str(conf.get("description", conf.get("topic", ""))),
                "Conflicting sources/rules identified. Human decision needed.",
            )

    return traps


def _build_proposals(mission_name: str, explore: dict[str, Any], merged_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    for d in explore.get("definitions") or []:
        if isinstance(d, dict) and d.get("term"):
            meaning = str(d.get("meaning", ""))
            srcs = _as_list_of_str(d.get("source"))
            proposals.append(
                {
                    "mission": mission_name,
                    "type": "definition",
                    "topic": str(d.get("term")),
                    "decision": meaning,
                    "recommendation": meaning,
                    "source": ", ".join(srcs),
                    "sources": srcs,
                    "approved": False,
                }
            )
    for q in explore.get("questions") or []:
        if isinstance(q, dict) and q.get("question"):
            rec = str(q.get("recommendation", ""))
            proposals.append(
                {
                    "mission": mission_name,
                    "type": "decision",
                    "topic": str(q.get("question")),
                    "decision": rec,
                    "recommendation": rec,
                    "source": "",
                    "sources": [],
                    "approved": False,
                }
            )
    for it in merged_items:
        if it.get("status") == "escalated":
            srcs = list(it.get("sources") or [])
            ans = str(it.get("answer", ""))
            for op in it.get("open_points") or []:
                proposals.append(
                    {
                        "mission": mission_name,
                        "type": "open_point",
                        "topic": str(op),
                        "decision": ans,
                        "recommendation": ans,
                        "source": ", ".join(srcs),
                        "sources": srcs,
                        "approved": False,
                    }
                )
    return proposals


def _update_index(run_id: str, mission_name: str, created: str) -> None:
    index_path = RUNS_DIR / "index.json"
    entries = _read_json(index_path, default=[])
    if not isinstance(entries, list):
        entries = []
    entries = [e for e in entries if isinstance(e, dict) and e.get("run_id") != run_id]
    entries.insert(
        0,
        {
            "run_id": run_id,
            "mission": mission_name,
            "created": created,
            "path": f"{run_id}/results.json",
        },
    )
    _write_json(index_path, entries)


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------


def run(
    mission_path: str,
    limit: int | None = None,
    model: str | None = None,
    *,
    resume: str | None = None,
    skip_critic: bool = False,
    workers: int | None = None,
) -> str:
    """Run the full pipeline for one mission, write runs/<run_id>/*.json, update runs/index.json.
    Returns run_id."""
    mission = _load_mission(mission_path)
    mission_name = str(mission["name"])
    data_dir = _resolve_path(str(mission["data_dir"]))

    created = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    if resume:
        run_id = resume
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_id = f"{stamp}-{mission_name}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Determine worker count (default 1 for local servers, 4 for cloud APIs).
    solve_model = _step_model(mission, "solve", model)
    explore_model = _step_model(mission, "explore", model)
    critic_model = _step_model(mission, "critic", model)
    if workers is None:
        solve_cfg = llm.resolve_config("solve", model=solve_model)
        workers = 1 if solve_cfg["local"] else 4
    workers = max(1, workers)

    # 0. Load data, profile, checks & approved knowledge
    ds = data_tools.load(str(data_dir))
    prof = data_tools.profile(ds)
    checks = data_tools.run_checks(ds, mission)
    _write_json(run_dir / "profile.json", prof)
    _write_json(run_dir / "checks.json", checks)

    try:
        knowledge = data_tools.load_knowledge(mission) or ""
    except NotImplementedError:
        knowledge = ""

    tasks = _resolve_tasks(mission, ds, data_dir)
    system_prompt = _build_system_prompt(mission, knowledge)

    # 1. EXPLORE (1 call, cached on resume)
    explore_path = run_dir / "explore.json"
    explore = _read_json(explore_path) if resume else None
    if explore is None:
        explore_tpl = (PROMPTS_DIR / "01_explore.md").read_text(encoding="utf-8")
        explore_user = _fill_template(
            explore_tpl,
            {
                "tasks": json.dumps(tasks, ensure_ascii=False, indent=2),
                "checks": json.dumps(checks, ensure_ascii=False, indent=2),
                "profile": json.dumps(prof, ensure_ascii=False, indent=2),
            },
        )
        explore = llm.chat(
            system_prompt,
            explore_user,
            step="explore",
            run_id=run_id,
            model=explore_model,
        )
        _write_json(explore_path, explore)

    explore_str = _compact_explore(explore)

    # 2. SOLVE (+ compute loop) per task & item
    solve_tpl = (PROMPTS_DIR / "02_solve.md").read_text(encoding="utf-8")
    critic_tpl = (PROMPTS_DIR / "03_critic.md").read_text(encoding="utf-8")

    solve_path = run_dir / "solve.json"
    comp_path = run_dir / "computations.json"
    critic_path = run_dir / "critic.json"

    existing_solves: dict[str, dict[str, Any]] = {}
    if resume:
        for s in _read_json(solve_path, default=[]) or []:
            if isinstance(s, dict):
                existing_solves[f"{s.get('task_id')}::{s.get('id')}"] = s

    all_computations: list[dict[str, Any]] = list(_read_json(comp_path, default=[]) or []) if resume else []
    all_solves: list[dict[str, Any]] = []
    # Keep (task, item, solve_answer) aligned for CRITIC.
    solved_records: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    prior_results: list[dict[str, Any]] = []

    for task in tasks:
        task_items = data_tools.items(ds, mission, task)
        if limit is not None and limit > 0:
            task_items = task_items[:limit]

        task_solves_ordered: list[tuple[int, dict[str, Any], dict[str, Any]]] = []

        def _work_solve(idx: int, item: dict[str, Any]) -> tuple[int, dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
            item_id = str(item.get("id") or task["id"])
            cache_key = f"{task['id']}::{item_id}"
            if cache_key in existing_solves:
                return idx, item, existing_solves[cache_key], []
            ans, comps = _solve_item(
                system_prompt=system_prompt,
                solve_tpl=solve_tpl,
                explore_str=explore_str,
                mission=mission,
                ds=ds,
                task=task,
                item=item,
                prior_results=list(prior_results),
                run_id=run_id,
                model=solve_model,
            )
            return idx, item, ans, comps

        if workers == 1 or len(task_items) <= 1:
            for idx, item in enumerate(task_items):
                _, it, ans, comps = _work_solve(idx, item)
                task_solves_ordered.append((idx, it, ans))
                all_computations.extend(comps)
                _write_json(solve_path, all_solves + [x[2] for x in task_solves_ordered])
                _write_json(comp_path, all_computations)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_work_solve, idx, item) for idx, item in enumerate(task_items)]
                for fut in as_completed(futures):
                    idx, it, ans, comps = fut.result()
                    task_solves_ordered.append((idx, it, ans))
                    all_computations.extend(comps)
            task_solves_ordered.sort(key=lambda x: x[0])
            _write_json(solve_path, all_solves + [x[2] for x in task_solves_ordered])
            _write_json(comp_path, all_computations)

        for _, it, ans in task_solves_ordered:
            all_solves.append(ans)
            solved_records.append((task, it, ans))
            prior_results.append(
                {
                    "id": ans.get("id"),
                    "task_id": ans.get("task_id"),
                    "answer": ans.get("answer"),
                    "details": ans.get("details"),
                    "status": _derive_solve_status(ans),
                    "sources": ans.get("sources"),
                }
            )

    _write_json(solve_path, all_solves)
    _write_json(comp_path, all_computations)

    # 3. CRITIC per item (optional via --skip-critic)
    existing_critics: dict[str, dict[str, Any]] = {}
    if resume:
        for c in _read_json(critic_path, default=[]) or []:
            if isinstance(c, dict):
                existing_critics[f"{c.get('task_id')}::{c.get('id')}"] = c

    critics_by_key: dict[str, dict[str, Any]] = {}
    if not skip_critic:
        critic_cfg = llm.resolve_config("critic", model=critic_model)
        critic_workers = 1 if critic_cfg["local"] else workers

        def _work_critic(rec: tuple[dict[str, Any], dict[str, Any], dict[str, Any]]) -> tuple[str, dict[str, Any]]:
            t_obj, it_obj, ans_obj = rec
            key = f"{t_obj['id']}::{ans_obj.get('id')}"
            if key in existing_critics:
                return key, existing_critics[key]
            c_out = _critic_item(
                system_prompt=system_prompt,
                critic_tpl=critic_tpl,
                explore_str=explore_str,
                task=t_obj,
                item=it_obj,
                solve_answer=ans_obj,
                run_id=run_id,
                model=critic_model,
            )
            return key, c_out

        if critic_workers == 1 or len(solved_records) <= 1:
            for rec in solved_records:
                k, c_out = _work_critic(rec)
                critics_by_key[k] = c_out
                _write_json(critic_path, list(critics_by_key.values()))
        else:
            with ThreadPoolExecutor(max_workers=critic_workers) as pool:
                futures = [pool.submit(_work_critic, rec) for rec in solved_records]
                for fut in as_completed(futures):
                    k, c_out = fut.result()
                    critics_by_key[k] = c_out
            _write_json(critic_path, list(critics_by_key.values()))

    # 4. Deterministic Merge + Post-Guardrails -> results.json
    merged_items: list[dict[str, Any]] = []
    for t_obj, _, ans_obj in solved_records:
        key = f"{t_obj['id']}::{ans_obj.get('id')}"
        merged_items.append(_merge_item(ans_obj, critics_by_key.get(key), ds, mission))

    # Sort escalated -> uncertain -> verified (matches frontend expectation).
    merged_items.sort(key=lambda x: -STATUS_ORDER.get(x["status"], 1))

    traps = _merge_traps(checks, explore)
    total_tokens, total_cost = _summarize_usage(run_dir)

    open_questions = [
        {"question": str(q.get("question", "")), "recommendation": str(q.get("recommendation", ""))}
        for q in (explore.get("questions") or [])
        if isinstance(q, dict) and q.get("question")
    ]
    for mq in mission.get("open_questions") or []:
        if isinstance(mq, str) and mq.strip():
            open_questions.append({"question": mq.strip(), "recommendation": ""})
        elif isinstance(mq, dict) and mq.get("question"):
            open_questions.append(
                {"question": str(mq["question"]), "recommendation": str(mq.get("recommendation", ""))}
            )

    conflicts = [
        {
            "topic": str(c.get("topic", "")),
            "sources": _as_list_of_str(c.get("sources")),
            "description": str(c.get("description", "")),
        }
        for c in (explore.get("conflicts") or [])
        if isinstance(c, dict)
    ]

    results: dict[str, Any] = {
        "mission": mission_name,
        "run_id": run_id,
        "created": created,
        "summary": {
            "items": len(merged_items),
            "verified": sum(1 for x in merged_items if x["status"] == "verified"),
            "uncertain": sum(1 for x in merged_items if x["status"] == "uncertain"),
            "escalated": sum(1 for x in merged_items if x["status"] == "escalated"),
            "traps_found": len(traps),
            "tokens": total_tokens,
            "cost_usd": total_cost,
        },
        "traps": traps,
        "items": merged_items,
        "open_questions": open_questions,
        "conflicts": conflicts,
    }

    _write_json(run_dir / "results.json", results)
    _update_index(run_id, mission_name, created)

    # 5. Save knowledge proposals (human approves them into wiki/)
    proposals = _build_proposals(mission_name, explore, merged_items)
    try:
        data_tools.save_proposals(run_id, proposals)
    except NotImplementedError:
        _write_json(run_dir / "proposals.json", proposals)

    return run_id


def main() -> None:
    p = argparse.ArgumentParser(description="beeyondminds agent harness")
    p.add_argument("--mission", required=True, help="path to missions/<name>.yaml")
    p.add_argument("--limit", type=int, default=None, help="max items per task (for development)")
    p.add_argument("--model", default=None, help="override LLM_MODEL for all steps")
    p.add_argument("--resume", default=None, help="existing run_id to resume from checkpoints")
    p.add_argument("--skip-critic", action="store_true", help="skip CRITIC step (dev mode)")
    p.add_argument("--workers", type=int, default=None, help="parallel workers (default: 1 local, 4 cloud)")
    a = p.parse_args()
    print(
        run(
            a.mission,
            a.limit,
            a.model,
            resume=a.resume,
            skip_critic=a.skip_critic,
            workers=a.workers,
        )
    )


if __name__ == "__main__":
    main()

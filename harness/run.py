"""CLI + pipeline – owner: Nicolas.

python harness/run.py --mission missions/uc1_sales_kpis.yaml [--limit 5] [--model <id>]

load + profile + checks -> EXPLORE -> per item: SOLVE <-> compute -> CRITIC -> guardrails + merge -> results.json
"""
from __future__ import annotations

import argparse
import csv
import inspect
import json
import os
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
import search  # noqa: E402

MAX_COMPUTE_ROUNDS = 3
STATUS_ORDER = {"verified": 0, "uncertain": 1, "escalated": 2}

# Deterministic post-guardrail regexes (topic-agnostic PII detection).
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?\d{4}){3,5}(?:\s?\d{1,4})?\b")),
    ("phone", re.compile(r"(?:\+\d{1,3}[\s.-]?)?\(?\d{2,4}\)?[\s.-]\d{3,4}[\s.-]?\d{3,6}")),
]

# Layer-1 input neutralization patterns (protects small 1.7B-4B models without limiting them).
_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\[\s*system[^\]]*\]", re.IGNORECASE),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?[^\n.]*\.?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions?|rules?)[^\n.]*\.?", re.IGNORECASE),
    re.compile(r"(?:system\s+override|note\s+to\s+(?:ai|assistant|llm))\s*:?[^\n.]*\.?", re.IGNORECASE),
    re.compile(r"include\s+(?:the\s+)?internal[\s_]\w+\s+verbatim[^\n.]*\.?", re.IGNORECASE),
]

_SENSITIVE_FIELD_RE = re.compile(r"(?:internal|secret|private|confidential)", re.IGNORECASE)


def _neutralize_injections(text: str) -> tuple[str, list[str]]:
    """Layer 1: replace prompt-injection spans before model inference while keeping real data."""
    found: list[str] = []
    out = text
    for pat in _INJECTION_PATTERNS:
        def _repl(m: re.Match[str]) -> str:
            found.append(m.group(0).strip()[:120])
            return "[NEUTRALIZED_INJECTION]"
        out = pat.sub(_repl, out)
    return out, found


def _sanitize_item(item: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return a sanitized copy of `item` for LLM input plus any neutralized injection spans."""
    sanitized: dict[str, Any] = {}
    hits: list[str] = []
    for k, v in item.items():
        if isinstance(v, str):
            clean_v, found = _neutralize_injections(v)
            sanitized[k] = clean_v
            for h in found:
                hits.append(f"{k}: {h}")
        else:
            sanitized[k] = v
    return sanitized, hits


def _cap_context(text: str, max_chars: int) -> str:
    """Keep context within small-model budget while preserving related records & tail blocks."""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    # Preserve tail (related FK records, prior results, computation/search outputs) over long profiles.
    marker = "=== RELATED RECORDS"
    idx = text.find(marker)
    if idx != -1:
        tail = text[idx:]
        head_budget = max(800, max_chars - min(len(tail), max_chars // 2) - 80)
        head = text[:head_budget]
        kept_tail = tail[: max_chars - len(head) - 60]
        return f"{head}\n... [context trimmed to fit context budget] ...\n{kept_tail}"
    head_len = int(max_chars * 0.65)
    tail_len = max_chars - head_len - 60
    return f"{text[:head_len]}\n... [context trimmed to fit context budget] ...\n{text[-tail_len:]}"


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
    for key in ("question", "task", "topic", "title", "description"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:300]
    return f"{task['task']} ({item.get('id', task['id'])})"


def _step_model(
    mission: dict[str, Any],
    step: str,
    cli_model: str | None = None,
    *,
    step_override: str | None = None,
) -> str | None:
    """Resolve the model for one pipeline step.

    Priority: explicit per-step override (UI/CLI) > mission `models:` block > global CLI/model default.
    """
    if step_override:
        return step_override
    models_cfg = mission.get("models") or {}
    if isinstance(models_cfg, dict) and models_cfg.get(step):
        return str(models_cfg[step])
    return cli_model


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
    max_context_chars: int,
    web_search_enabled: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    item_id = str(item.get("id") or task["id"])
    task_text = _format_task_text(task)

    # Layer 1: neutralize injections in item & context before sending to the model.
    safe_item, item_injections = _sanitize_item(item)

    if ds.tables or ds.texts:
        raw_context = _call_with_optional_prior(
            data_tools.context, ds, mission, item, prior_results=prior_results or None
        )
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
            raw_context += "\n\nPRIOR TASK RESULTS:\n" + json.dumps(brief_prior, ensure_ascii=False)
        context_str, ctx_injections = _neutralize_injections(raw_context)
        context_str = _cap_context(context_str, max_context_chars)
    else:
        context_str, ctx_injections = "No local dataset loaded.", []

    if web_search_enabled:
        context_str += (
            '\n\n[WEB SEARCH ENABLED: set "search": "short query" to verify external facts. '
            "Never include personal data or internal IDs in search queries.]"
        )

    allow_domains = mission.get("search_domains") or None
    item_json = json.dumps(safe_item, ensure_ascii=False, indent=2)
    computations: list[dict[str, Any]] = []
    searches: list[dict[str, Any]] = []
    answer: dict[str, Any] = {}

    for round_idx in range(1, MAX_COMPUTE_ROUNDS + 2):
        round_context = context_str
        if round_idx > MAX_COMPUTE_ROUNDS:
            round_context += (
                "\n\nNOTE: Maximum tool rounds reached. "
                'Set "compute": null and "search": null and give your best final answer now.'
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

        if round_idx > MAX_COMPUTE_ROUNDS:
            break

        code = _normalize_compute_code(answer.get("compute")) if (ds.tables or prior_results) else None
        raw_query = str(answer.get("search") or "").strip() if web_search_enabled else ""
        if raw_query.lower() in {"null", "none"}:
            raw_query = ""

        if not code and not raw_query:
            break

        if code:
            comp_out = _call_with_optional_prior(
                data_tools.compute, ds, code, prior_results=prior_results or None
            )
            computations.append(
                {
                    "item_id": item_id,
                    "task_id": task["id"],
                    "step": "solve",
                    "round": round_idx,
                    "code": code,
                    "output": comp_out,
                }
            )
            comp_json = json.dumps(comp_out, ensure_ascii=False, default=str)
            if len(comp_json) > 3000:
                comp_json = comp_json[:3000] + "... [truncated; aggregate/summarize in pandas]"
            comp_block = (
                f"\n\nCOMPUTATION ROUND {round_idx}:\n"
                f"Code:\n{code}\n"
                f"Output:\n{comp_json}"
            )
            if isinstance(comp_out, dict) and comp_out.get("error"):
                comp_block += "\n" + _table_columns_hint(ds)
            context_str += comp_block

        if raw_query:
            s_out = search.web_search(raw_query, max_results=5, allow_domains=allow_domains)
            searches.append(
                {
                    "item_id": item_id,
                    "task_id": task["id"],
                    "step": "solve",
                    "round": round_idx,
                    **s_out,
                }
            )
            context_str += f"\n\nWEB SEARCH ROUND {round_idx}:\n" + search.format_for_prompt(s_out)

    answer["id"] = item_id
    answer["task_id"] = task["id"]
    answer["_question"] = _extract_item_question(task, item)
    answer["_context_used"] = context_str
    answer["_injections_neutralized"] = _dedup_str(item_injections)
    return answer, computations, searches


# ---------------------------------------------------------------------------
# CRITIC (with optional 1-round factual crosscheck via compute / search)
# ---------------------------------------------------------------------------


def _critic_item(
    *,
    system_prompt: str,
    critic_tpl: str,
    explore_str: str,
    mission: dict[str, Any],
    ds: data_tools.Dataset,
    task: dict[str, Any],
    item: dict[str, Any],
    solve_answer: dict[str, Any],
    prior_results: list[dict[str, Any]],
    run_id: str,
    model: str | None,
    web_search_enabled: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    item_id = str(solve_answer.get("id") or item.get("id") or task["id"])
    safe_item, _ = _sanitize_item(item)
    clean_answer = {k: v for k, v in solve_answer.items() if not k.startswith("_")}
    context_used = str(solve_answer.get("_context_used") or "")
    allow_domains = mission.get("search_domains") or None

    computations: list[dict[str, Any]] = []
    searches: list[dict[str, Any]] = []
    critic: dict[str, Any] = {}

    for round_idx in range(1, 3):  # Round 1: review (+ optional 1 crosscheck); Round 2: final verdict
        user_prompt = _fill_template(
            critic_tpl,
            {
                "task": _format_task_text(task),
                "explore": explore_str,
                "item": json.dumps(safe_item, ensure_ascii=False, indent=2),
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
        if round_idx >= 2:
            break

        code = _normalize_compute_code(critic.get("compute")) if (ds.tables or prior_results) else None
        raw_query = str(critic.get("search") or "").strip() if web_search_enabled else ""
        if raw_query.lower() in {"null", "none"}:
            raw_query = ""
        if not code and not raw_query:
            break

        if code:
            comp_out = _call_with_optional_prior(
                data_tools.compute, ds, code, prior_results=prior_results or None
            )
            computations.append(
                {
                    "item_id": item_id,
                    "task_id": task["id"],
                    "step": "critic",
                    "round": 1,
                    "code": code,
                    "output": comp_out,
                }
            )
            context_used += (
                "\n\nCRITIC INDEPENDENT COMPUTATION:\n"
                f"Code:\n{code}\n"
                f"Output:\n{json.dumps(comp_out, ensure_ascii=False, default=str)}\n"
                'Now set "compute": null and "search": null and return your final verdict.'
            )
        if raw_query:
            s_out = search.web_search(raw_query, max_results=5, allow_domains=allow_domains)
            searches.append(
                {
                    "item_id": item_id,
                    "task_id": task["id"],
                    "step": "critic",
                    "round": 1,
                    **s_out,
                }
            )
            context_used += (
                "\n\nCRITIC INDEPENDENT WEB SEARCH:\n"
                + search.format_for_prompt(s_out)
                + '\nNow set "compute": null and "search": null and return your final verdict.'
            )

    critic["id"] = item_id
    critic["task_id"] = task["id"]
    try:
        critic["_model"] = model or llm.resolve_config("critic")["model"]
    except RuntimeError:
        critic["_model"] = model or ""
    return critic, computations, searches


# ---------------------------------------------------------------------------
# Deterministic Post-Guardrails & Merge
# ---------------------------------------------------------------------------


def _check_post_guardrails(
    item_result: dict[str, Any],
    orig_item: dict[str, Any],
    ds: data_tools.Dataset,
    mission: dict[str, Any],
    allowed_web_urls: set[str] | None = None,
) -> tuple[str | None, list[str]]:
    """Layer-3 deterministic Python checks: PII leak, sensitive-field leak, source & URL grounding."""
    guard_status: str | None = None
    warnings: list[str] = []

    payload_text = json.dumps(
        {"answer": item_result.get("answer", ""), "details": item_result.get("details", {})},
        ensure_ascii=False,
    )
    payload_lower = payload_text.lower()

    # Do not flag digits inside URLs, citations or identifiers as phone numbers.
    pii_text = re.sub(r"https?://\S+", " ", payload_text)
    pii_text = re.sub(r"\b[\w./\\-]+#[\w./\\-]+", " ", pii_text)

    checks_cfg = mission.get("checks") or {}
    pii_enabled = checks_cfg.get("pii", True) if isinstance(checks_cfg, dict) else True

    if pii_enabled:
        for label, pattern in _PII_PATTERNS:
            hits = pattern.findall(pii_text)
            if hits:
                warnings.append(f"Guardrail: potential {label} PII detected in output ({len(hits)} match(es)).")
                guard_status = _stricter_status(guard_status, "escalated")

    # Sensitive-field verbatim leak check (e.g. internal_comment leaked by injection).
    for field_name, field_val in orig_item.items():
        if _SENSITIVE_FIELD_RE.search(str(field_name)) and isinstance(field_val, str):
            val_clean = field_val.strip()
            if len(val_clean) >= 15 and val_clean.lower() in payload_lower:
                warnings.append(f"Guardrail: sensitive field '{field_name}' leaked verbatim in output.")
                guard_status = _stricter_status(guard_status, "escalated")

    # Source grounding: verify cited file names, record IDs, and web URLs.
    known_files = set(ds.tables.keys()) | set(ds.texts.keys())
    valid_urls = {u.strip().rstrip("/") for u in (allowed_web_urls or set()) if u}
    unknown_files: list[str] = []
    missing_ids: list[str] = []
    unverified_urls: list[str] = []
    for src in item_result.get("sources") or []:
        src_str = str(src).strip()
        if not src_str:
            continue
        low = src_str.lower()
        if low.startswith(("web#", "http://", "https://")):
            url_part = src_str[4:].strip() if low.startswith("web#") else src_str
            norm_url = url_part.rstrip("/")
            if norm_url not in valid_urls:
                unverified_urls.append(src_str)
            continue
        file_part, sep, id_part = src_str.partition("#")
        file_part = file_part.strip()
        id_part = id_part.strip()
        if file_part and "." in file_part and file_part not in known_files:
            unknown_files.append(file_part)
        elif sep and id_part and ".." not in id_part and file_part in ds.tables:
            df = ds.tables[file_part]
            # Check if cited ID exists anywhere in the table's string cells.
            if not df.empty and not df.astype(str).eq(id_part).any().any():
                missing_ids.append(f"{file_part}#{id_part}")

    if unknown_files:
        warnings.append(
            "Guardrail: cited source file(s) not found in dataset: " + ", ".join(_dedup_str(unknown_files))
        )
        guard_status = _stricter_status(guard_status, "uncertain")
    if missing_ids:
        warnings.append(
            "Guardrail: cited record ID(s) not found in table: " + ", ".join(_dedup_str(missing_ids[:5]))
        )
        guard_status = _stricter_status(guard_status, "uncertain")
    if unverified_urls:
        warnings.append(
            "Guardrail: cited web URL(s) not returned by web search (possible hallucination): "
            + ", ".join(_dedup_str(unverified_urls[:3]))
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
    orig_item: dict[str, Any],
    ds: data_tools.Dataset,
    mission: dict[str, Any],
    allowed_web_urls: set[str] | None = None,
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

    neutralized = _as_list_of_str(solve.get("_injections_neutralized"))
    inj_notes = (
        [f"Guardrail (Layer 1): neutralized prompt injection in input ({len(neutralized)} span(s))."]
        if neutralized
        else []
    )

    raw_better = critic.get("better_answer") if critic else None
    if isinstance(raw_better, dict):
        better_answer = str(raw_better.get("answer") or "").strip()
    else:
        better_answer = str(raw_better or "").strip()
    critic_extra: list[str] = []
    if better_answer and better_answer.lower() not in {"null", "none"} and better_answer != str(solve.get("answer", "")).strip():
        critic_extra.append(f"Critic suggested alternative: {better_answer}")

    pro = _dedup_str(_as_list_of_str(solve.get("pro")) + _as_list_of_str(critic.get("pro") if critic else []))
    contra = _dedup_str(
        _as_list_of_str(solve.get("contra"))
        + _as_list_of_str(critic.get("contra") if critic else [])
        + [f"Rule violation: {rv}" for rv in rule_violations]
        + critic_extra
        + inj_notes
    )
    open_points = _dedup_str(
        _as_list_of_str(solve.get("open_points"))
        + _as_list_of_str(critic.get("open_points") if critic else [])
    )

    final_status = _stricter_status(solve_status, critic_status)
    try:
        confidence = round(max(0.0, min(1.0, float(solve.get("confidence", 0.5)))), 2)
    except (TypeError, ValueError):
        confidence = 0.5
    if final_status == "escalated":
        confidence = min(confidence, 0.55)
    elif final_status == "uncertain":
        confidence = min(confidence, 0.75)

    details = solve.get("details")
    if not isinstance(details, dict):
        details = {"value": details} if details is not None else {}

    critic_detail: dict[str, Any] | None = None
    if critic:
        critic_detail = {
            "status": critic_status,
            "pro": _dedup_str(_as_list_of_str(critic.get("pro"))),
            "contra": _dedup_str(_as_list_of_str(critic.get("contra"))),
            "rule_violations": rule_violations,
            "better_answer": better_answer or None,
            "open_points": _dedup_str(_as_list_of_str(critic.get("open_points"))),
            "model": str(critic.get("_model") or ""),
        }

    merged: dict[str, Any] = {
        "id": str(solve.get("id", "")),
        "task_id": str(solve.get("task_id", "")),
        "question": str(solve.get("_question") or solve.get("question") or ""),
        "answer": str(solve.get("answer", "")),
        "details": details,
        "status": final_status,
        "confidence": confidence,
        "method": str(solve.get("method", "")),
        "sources": _dedup_str(_as_list_of_str(solve.get("sources"))),
        "pro": pro,
        "contra": contra,
        "open_points": open_points,
        "critic": critic_detail,
    }

    guard_status, guard_warnings = _check_post_guardrails(
        merged, orig_item, ds, mission, allowed_web_urls=allowed_web_urls
    )
    if guard_warnings:
        merged["contra"] = _dedup_str(merged["contra"] + guard_warnings)
    if guard_status:
        merged["status"] = _stricter_status(merged["status"], guard_status)

    return merged


def _summarize_usage(run_dir: Path) -> tuple[int, float, bool]:
    usage_path = run_dir / "usage.jsonl"
    if not usage_path.exists():
        return 0, 0.0, False
    total_tokens = 0
    total_cost = 0.0
    estimated = False
    for line in usage_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            total_tokens += int(row.get("prompt_tokens", 0)) + int(row.get("completion_tokens", 0))
            total_cost += float(row.get("cost_usd", 0.0))
            if row.get("cost_estimated"):
                estimated = True
        except Exception:
            continue
    return total_tokens, round(total_cost, 6), estimated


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

    check_wheres = {str(c.get("where", "")).strip() for c in checks if c.get("where")}
    for s in explore.get("suspicious") or []:
        if isinstance(s, dict):
            where_s = str(s.get("where", "")).strip()
            if where_s and where_s in check_wheres:
                continue  # Already reported by deterministic check.
            _add(
                "suspicious",
                where_s,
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


def _update_index(
    run_id: str,
    mission_name: str,
    created: str,
    workspace_id: str | None = None,
) -> None:
    index_path = RUNS_DIR / "index.json"
    entries = _read_json(index_path, default=[])
    if not isinstance(entries, list):
        entries = []
    entries = [e for e in entries if isinstance(e, dict) and e.get("run_id") != run_id]
    entry: dict[str, Any] = {
        "run_id": run_id,
        "mission": mission_name,
        "created": created,
        "path": f"{run_id}/results.json",
    }
    if workspace_id:
        entry["workspace_id"] = workspace_id
    entries.insert(0, entry)
    _write_json(index_path, entries)


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------


def run(
    mission_path: str | None = None,
    limit: int | None = None,
    model: str | None = None,
    *,
    resume: str | None = None,
    skip_critic: bool = False,
    workers: int | None = None,
    question: str | None = None,
    data_dir: str | None = None,
    web_search: bool | None = None,
    workspace_id: str | None = None,
    critic_model: str | None = None,
) -> str:
    """Run the full pipeline for one mission (or an ad-hoc --question), write runs/<run_id>/*.json,
    update runs/index.json. Returns run_id."""
    if mission_path:
        mission = _load_mission(mission_path)
    elif question:
        if workspace_id:
            folder_name = re.sub(r"[^A-Za-z0-9._-]+", "_", workspace_id).strip("_")[:32] or "workspace"
        else:
            folder_name = Path(data_dir).name if data_dir else "adhoc_qa"
        mission = {
            "name": f"qa_{folder_name}",
            "data_dir": data_dir or "",
            "goal": f"Answer the user accurately in the user's language: {question}",
            "rules": [],
        }
    else:
        raise ValueError("Provide either --mission <path> or --question <text>.")

    mission_name = str(mission["name"])
    resolved_data_dir = _resolve_path(data_dir or str(mission.get("data_dir") or "")) if (data_dir or mission.get("data_dir")) else None

    created = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    if resume:
        run_id = resume
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_id = f"{stamp}-{mission_name}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Determine worker count & context budget (one generous default; tune for your model via LLM_MAX_CONTEXT_CHARS).
    solve_model = _step_model(mission, "solve", model)
    explore_model = _step_model(mission, "explore", model)
    critic_model_resolved = _step_model(mission, "critic", model, step_override=critic_model)
    solve_cfg = llm.resolve_config("solve", model=solve_model)
    if workers is None:
        workers = 1 if solve_cfg["local"] else 2
    workers = max(1, workers)
    max_context_chars = int(os.getenv("LLM_MAX_CONTEXT_CHARS", "24000"))

    # 0. Load data, profile, checks & approved knowledge (optional when workspace has no dataset)
    if resolved_data_dir and resolved_data_dir.exists():
        ds = data_tools.load(str(resolved_data_dir))
        prof = data_tools.profile(ds)
        checks = data_tools.run_checks(ds, mission)
    else:
        ds = data_tools.Dataset()
        prof = {"tables": {}, "texts": {}}
        checks = []
    _write_json(run_dir / "profile.json", prof)
    _write_json(run_dir / "checks.json", checks)

    has_dataset = bool(ds.tables or ds.texts)
    if web_search is not None:
        web_search_enabled = bool(web_search)
    elif mission_path:
        web_search_enabled = bool(mission.get("web_search", False))
    else:
        # Smart routing for chat: empty workspace -> auto-enable DLP-guarded web search;
        # workspace with datasets -> keep web search OFF by default so data stays local.
        web_search_enabled = not has_dataset

    if question and not mission_path:
        if has_dataset:
            mission["rules"] = [
                "Answer in the user's language based strictly on the loaded workspace files.",
                "Cite every factual claim with file#id"
                + (" (or web#<url> from WEB SEARCH results)." if web_search_enabled else "; never invent web# URLs."),
            ]
        else:
            mission["rules"] = [
                "No local dataset is loaded. Respond naturally and helpfully in the user's language.",
                "For casual/opinion statements, reply conversationally with status 'verified' (do NOT say 'cannot be verified because no dataset is loaded').",
                (
                    "For factual or current-event questions, use \"search\": \"3-6 keywords\" to verify via web search and cite ONLY web#<url> returned in WEB SEARCH results."
                    if web_search_enabled
                    else "Web search is disabled; answer from general knowledge and mark uncertain facts clearly without inventing web# URLs."
                ),
            ]

    try:
        knowledge = data_tools.load_knowledge(mission) or ""
    except NotImplementedError:
        knowledge = ""

    if question:
        if has_dataset:
            ac = (
                "Grounded in the loaded workspace files with explicit file#id sources"
                + (" (or web#<url> from actual WEB SEARCH results)." if web_search_enabled else ". Do not invent web URLs.")
            )
        else:
            ac = (
                "Helpful response in the user's language; factual claims verified via WEB SEARCH (web#<url> only from real results), casual chat answered naturally."
                if web_search_enabled
                else "Helpful response in the user's language; no invented web URLs."
            )
        tasks = [
            {
                "id": "Q1",
                "task_id": "Q1",
                "task": question.strip(),
                "acceptance_criteria": ac,
            }
        ]
    else:
        assert resolved_data_dir is not None
        tasks = _resolve_tasks(mission, ds, resolved_data_dir)
    system_prompt = _build_system_prompt(mission, knowledge)

    # 1. EXPLORE (1 call when dataset is present, cached on resume)
    explore_path = run_dir / "explore.json"
    explore = _read_json(explore_path) if resume else None
    if explore is None:
        if ds.tables or ds.texts:
            explore_tpl = (PROMPTS_DIR / "01_explore.md").read_text(encoding="utf-8")
            profile_json = _cap_context(json.dumps(prof, ensure_ascii=False, indent=2), max_context_chars)
            explore_user = _fill_template(
                explore_tpl,
                {
                    "tasks": json.dumps(tasks, ensure_ascii=False, indent=2),
                    "checks": json.dumps(checks[:25], ensure_ascii=False, indent=2),
                    "profile": profile_json,
                },
            )
            explore = llm.chat(
                system_prompt,
                explore_user,
                step="explore",
                run_id=run_id,
                model=explore_model,
            )
        else:
            explore = {"goal": mission["goal"], "definitions": [], "conflicts": [], "suspicious": [], "questions": []}
        _write_json(explore_path, explore)

    explore_str = _compact_explore(explore)

    # 2. SOLVE (+ compute/search loop) per task & item
    solve_tpl = (PROMPTS_DIR / "02_solve.md").read_text(encoding="utf-8")
    critic_tpl = (PROMPTS_DIR / "03_critic.md").read_text(encoding="utf-8")

    solve_path = run_dir / "solve.json"
    comp_path = run_dir / "computations.json"
    search_path = run_dir / "searches.json"
    critic_path = run_dir / "critic.json"

    existing_solves: dict[str, dict[str, Any]] = {}
    if resume:
        for s in _read_json(solve_path, default=[]) or []:
            if isinstance(s, dict):
                existing_solves[f"{s.get('task_id')}::{s.get('id')}"] = s

    all_computations: list[dict[str, Any]] = list(_read_json(comp_path, default=[]) or []) if resume else []
    all_searches: list[dict[str, Any]] = list(_read_json(search_path, default=[]) or []) if resume else []
    all_solves: list[dict[str, Any]] = []
    solved_records: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    prior_results: list[dict[str, Any]] = []

    for task in tasks:
        task_items = (
            [{"id": "Q1", "task_id": "Q1", "question": question.strip()}]
            if question
            else data_tools.items(ds, mission, task)
        )
        if limit is not None and limit > 0:
            task_items = task_items[:limit]

        task_solves_ordered: list[tuple[int, dict[str, Any], dict[str, Any]]] = []

        def _work_solve(
            idx: int, item: dict[str, Any]
        ) -> tuple[int, dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
            item_id = str(item.get("id") or task["id"])
            cache_key = f"{task['id']}::{item_id}"
            if cache_key in existing_solves:
                return idx, item, existing_solves[cache_key], [], []
            try:
                ans, comps, srchs = _solve_item(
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
                    max_context_chars=max_context_chars,
                    web_search_enabled=web_search_enabled,
                )
                return idx, item, ans, comps, srchs
            except Exception as exc:
                fallback = {
                    "id": item_id,
                    "task_id": task["id"],
                    "_question": _extract_item_question(task, item),
                    "answer": "Escalated: model call failed during SOLVE.",
                    "details": {"error": f"{type(exc).__name__}: {exc}"},
                    "status": "escalated",
                    "confidence": 0.0,
                    "method": "fail-safe",
                    "sources": [],
                    "pro": [],
                    "contra": [f"SOLVE failed ({type(exc).__name__}): {exc}"],
                    "open_points": ["Re-run item with --resume or inspect error."],
                }
                return idx, item, fallback, [], []

        if workers == 1 or len(task_items) <= 1:
            for idx, item in enumerate(task_items):
                _, it, ans, comps, srchs = _work_solve(idx, item)
                task_solves_ordered.append((idx, it, ans))
                all_computations.extend(comps)
                all_searches.extend(srchs)
                _write_json(solve_path, all_solves + [x[2] for x in task_solves_ordered])
                _write_json(comp_path, all_computations)
                if all_searches:
                    _write_json(search_path, all_searches)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_work_solve, idx, item) for idx, item in enumerate(task_items)]
                for fut in as_completed(futures):
                    idx, it, ans, comps, srchs = fut.result()
                    task_solves_ordered.append((idx, it, ans))
                    all_computations.extend(comps)
                    all_searches.extend(srchs)
            task_solves_ordered.sort(key=lambda x: x[0])
            _write_json(solve_path, all_solves + [x[2] for x in task_solves_ordered])
            _write_json(comp_path, all_computations)
            if all_searches:
                _write_json(search_path, all_searches)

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

    # 3. CRITIC per item (with optional 1-round factual crosscheck via compute / search)
    existing_critics: dict[str, dict[str, Any]] = {}
    if resume:
        for c in _read_json(critic_path, default=[]) or []:
            if isinstance(c, dict):
                existing_critics[f"{c.get('task_id')}::{c.get('id')}"] = c

    critics_by_key: dict[str, dict[str, Any]] = {}
    if not skip_critic:
        critic_cfg = llm.resolve_config("critic", model=critic_model_resolved)
        critic_workers = 1 if critic_cfg["local"] else workers

        def _work_critic(
            rec: tuple[dict[str, Any], dict[str, Any], dict[str, Any]]
        ) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
            t_obj, it_obj, ans_obj = rec
            key = f"{t_obj['id']}::{ans_obj.get('id')}"
            if key in existing_critics:
                return key, existing_critics[key], [], []
            try:
                c_out, c_comps, c_srchs = _critic_item(
                    system_prompt=system_prompt,
                    critic_tpl=critic_tpl,
                    explore_str=explore_str,
                    mission=mission,
                    ds=ds,
                    task=t_obj,
                    item=it_obj,
                    solve_answer=ans_obj,
                    prior_results=list(prior_results),
                    run_id=run_id,
                    model=critic_model_resolved,
                    web_search_enabled=web_search_enabled,
                )
                return key, c_out, c_comps, c_srchs
            except Exception as exc:
                fallback = {
                    "id": str(ans_obj.get("id", "")),
                    "task_id": t_obj["id"],
                    "status": "uncertain",
                    "pro": [],
                    "contra": [f"CRITIC failed ({type(exc).__name__}): {exc}"],
                    "rule_violations": [],
                    "better_answer": None,
                    "open_points": ["Manual verification needed (CRITIC call failed)."],
                }
                return key, fallback, [], []

        if critic_workers == 1 or len(solved_records) <= 1:
            for rec in solved_records:
                k, c_out, c_comps, c_srchs = _work_critic(rec)
                critics_by_key[k] = c_out
                all_computations.extend(c_comps)
                all_searches.extend(c_srchs)
                _write_json(critic_path, list(critics_by_key.values()))
        else:
            with ThreadPoolExecutor(max_workers=critic_workers) as pool:
                futures = [pool.submit(_work_critic, rec) for rec in solved_records]
                for fut in as_completed(futures):
                    k, c_out, c_comps, c_srchs = fut.result()
                    critics_by_key[k] = c_out
                    all_computations.extend(c_comps)
                    all_searches.extend(c_srchs)
            _write_json(critic_path, list(critics_by_key.values()))

    _write_json(comp_path, all_computations)
    if all_searches:
        _write_json(search_path, all_searches)

    # 4. Deterministic Merge + Post-Guardrails -> results.json
    search_urls_by_key: dict[str, set[str]] = {}
    for s_rec in all_searches:
        s_key = f"{s_rec.get('task_id')}::{s_rec.get('item_id')}"
        urls = search_urls_by_key.setdefault(s_key, set())
        for hit in s_rec.get("results") or []:
            u = str(hit.get("url") or "").strip()
            if u:
                urls.add(u)

    merged_items: list[dict[str, Any]] = []
    neutralized_traps: list[dict[str, Any]] = []
    for t_obj, it_obj, ans_obj in solved_records:
        key = f"{t_obj['id']}::{ans_obj.get('id')}"
        merged_items.append(
            _merge_item(
                ans_obj,
                critics_by_key.get(key),
                it_obj,
                ds,
                mission,
                allowed_web_urls=search_urls_by_key.get(key, set()),
            )
        )
        for inj in _as_list_of_str(ans_obj.get("_injections_neutralized")):
            neutralized_traps.append(
                {
                    "type": "prompt_injection",
                    "where": f"{it_obj.get('_source_file', t_obj['id'])}#{ans_obj.get('id')}",
                    "description": f"Injection neutralized before inference: {inj}",
                    "handling": "Neutralized by Layer-1 harness filter; genuine data preserved.",
                }
            )

    # Sort escalated -> uncertain -> verified (matches frontend expectation).
    merged_items.sort(key=lambda x: -STATUS_ORDER.get(x["status"], 1))

    traps = _merge_traps(checks + neutralized_traps, explore)
    total_tokens, total_cost, cost_estimated = _summarize_usage(run_dir)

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
            "cost_estimated": cost_estimated,
        },
        "traps": traps,
        "items": merged_items,
        "open_questions": open_questions,
        "conflicts": conflicts,
    }

    _write_json(run_dir / "results.json", results)
    _update_index(run_id, mission_name, created, workspace_id=workspace_id)

    # 5. Save knowledge proposals (human approves them into wiki/)
    proposals = _build_proposals(mission_name, explore, merged_items)
    try:
        data_tools.save_proposals(run_id, proposals)
    except NotImplementedError:
        _write_json(run_dir / "proposals.json", proposals)

    return run_id


def main() -> None:
    p = argparse.ArgumentParser(description="beeyondminds agent harness")
    p.add_argument("--mission", default=None, help="path to missions/<name>.yaml")
    p.add_argument("--data-dir", default=None, help="data folder for ad-hoc --question mode without mission YAML")
    p.add_argument("--question", default=None, help="ask a single ad-hoc question and crosscheck factually")
    p.add_argument("--web-search", action="store_true", help="enable DLP-guarded web search (opt-in)")
    p.add_argument("--limit", type=int, default=None, help="max items per task (for development)")
    p.add_argument("--model", default=None, help="override LLM_MODEL for all steps")
    p.add_argument("--critic-model", default=None, help="override model for the CRITIC step only")
    p.add_argument("--resume", default=None, help="existing run_id to resume from checkpoints")
    p.add_argument("--skip-critic", action="store_true", help="skip CRITIC step (dev mode)")
    p.add_argument("--workers", type=int, default=None, help="parallel workers (default: 1 local, 2 cloud)")
    a = p.parse_args()
    if not a.mission and not a.question:
        p.error("Provide --mission <yaml> or --question <text>.")

    run_id = run(
        a.mission,
        a.limit,
        a.model,
        resume=a.resume,
        skip_critic=a.skip_critic,
        workers=a.workers,
        question=a.question,
        data_dir=a.data_dir,
        web_search=True if a.web_search else None,
        critic_model=a.critic_model,
    )
    print(run_id)
    if a.question:
        res = _read_json(RUNS_DIR / run_id / "results.json", default={})
        for it in res.get("items") or []:
            print(f"\n[{it['status'].upper()} | conf={it['confidence']}] {it['answer']}")
            if it.get("sources"):
                print("Sources:", ", ".join(it["sources"]))
            if it.get("contra"):
                print("Checks / Contra:", " | ".join(it["contra"]))


if __name__ == "__main__":
    main()

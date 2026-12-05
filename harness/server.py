"""Lightweight local HTTP server bridging frontend/ and harness/ – owner: Nicolas.

Zero extra dependencies (Python stdlib ThreadingHTTPServer).
Security:
  - Static files restricted strictly to frontend/ (never exposes .env or .git)
  - Same-origin only (no wildcard CORS)
  - mission restricted to missions/, workdir restricted to data/
  - endpoint restricted to known provider base URLs or localhost
  - Single active run guard (409 Conflict if busy)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import yaml

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent
FRONTEND_DIR = REPO_ROOT / "frontend"
RUNS_DIR = REPO_ROOT / "runs"
MISSIONS_DIR = REPO_ROOT / "missions"
DATA_DIR = REPO_ROOT / "data"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import llm  # noqa: E402
import run as harness_run  # noqa: E402
import search  # noqa: E402
import store  # noqa: E402

_RUN_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_MODELS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_MODELS_TTL_SEC = 600.0

_EXTRA_ALLOWED_HOSTS = {
    h.strip().lower()
    for h in os.getenv("HARNESS_ALLOWED_HOSTS", "").split(",")
    if h.strip()
}


def _allowed_hosts() -> set[str]:
    return {
        (urlparse(u).hostname or "").lower()
        for u in llm.PROVIDER_BASE_URLS.values()
    } | {"localhost", "127.0.0.1", "::1"} | _EXTRA_ALLOWED_HOSTS


logger = logging.getLogger("beeyondminds.server")
_ALLOWED_HOSTS = _allowed_hosts()


_PICK_FOLDER_SCRIPT = (
    "import sys, tkinter as tk; from tkinter import filedialog; "
    "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
    "init_dir = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None; "
    "p = filedialog.askdirectory(title='Workspace-Ordner wählen', initialdir=init_dir, mustexist=True); "
    "r.destroy(); print(p or '')"
)


def _pick_native_folder(initial_dir: str = "") -> str:
    """Open the native OS folder picker dialog in a clean child process (Windows/macOS/Linux)."""
    proc = subprocess.run(
        [sys.executable, "-c", _PICK_FOLDER_SCRIPT, initial_dir],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    return (proc.stdout or "").strip()


_FALLBACK_MODELS: dict[str, list[dict[str, Any]]] = {
    "api.anthropic.com": [
        {"id": "claude-opus-5-5", "name": "Claude Opus 5.5"},
        {"id": "claude-sonnet-5", "name": "Claude Sonnet 5"},
        {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5"},
        {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6"},
    ],
}


def _fetch_models(base_url: str, api_key: str) -> list[dict[str, Any]]:
    """Fetch available model IDs from an OpenAI-compatible `/models` endpoint (cached).

    Anthropic's compatibility layer is chat-completions-only, so a curated list is
    returned when its `/models` probe fails.
    """
    cache_key = base_url.rstrip("/")
    cached = _MODELS_CACHE.get(cache_key)
    if cached and (time.time() - cached[0]) < _MODELS_TTL_SEC:
        return cached[1]

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        req = urllib.request.Request(f"{cache_key}/models", headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (allowlisted host)
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))

        models: list[dict[str, Any]] = []
        for entry in payload.get("data") or []:
            if not isinstance(entry, dict):
                continue
            mid = str(entry.get("id") or "").strip()
            if not mid:
                continue
            pricing = entry.get("pricing") or {}
            models.append(
                {
                    "id": mid,
                    "name": str(entry.get("name") or mid),
                    "context": entry.get("context_length") or entry.get("context_window"),
                    "prompt_price": pricing.get("prompt") if isinstance(pricing, dict) else None,
                    "completion_price": pricing.get("completion") if isinstance(pricing, dict) else None,
                }
            )
    except Exception:
        host = (urlparse(cache_key).hostname or "").lower()
        fallback = _FALLBACK_MODELS.get(host)
        if fallback:
            models = [dict(m) for m in fallback]
        else:
            raise

    models.sort(key=lambda m: m["id"].lower())
    _MODELS_CACHE[cache_key] = (time.time(), models)
    return models


def _model_source(
    *,
    url: str = "",
    provider: str = "",
    preset_id: str = "",
    api_key: str = "",
) -> tuple[str, str]:
    """Resolve a model-list endpoint and key from request fields, preset or global config."""
    preset = store.get_preset_raw(preset_id) if preset_id else None
    base_url = (url or (preset.get("url") if preset else "") or "").strip()
    provider = str(provider or "").strip().lower()
    if not base_url and provider:
        base_url = llm.PROVIDER_BASE_URLS.get(provider, "")
    if not base_url:
        try:
            base_url = llm.resolve_config("solve")["base_url"]
        except RuntimeError:
            base_url = ""
    if not base_url or not _is_allowed_endpoint(base_url):
        raise ValueError("Missing or disallowed model endpoint.")
    key = (
        api_key
        or (preset.get("api_key") if preset else "")
        or os.getenv("LLM_API_KEY")
        or (store.get_setting("LLM_API_KEY") if store else "")
        or ""
    ).strip()
    if not key and llm.is_local_endpoint(base_url):
        key = "local"
    return base_url, key


def _build_verify_system(mission_name: str) -> str:
    rules = (HARNESS_DIR / "rules.md").read_text(encoding="utf-8")
    mission = (
        f"Name: {mission_name or 'verification'}\n"
        "Goal: Independently verify an existing answer and try to find counter-evidence."
    )
    return (
        rules.replace("{{mission}}", mission)
        .replace("{{knowledge}}", "None.")
        .replace("{{mission_rules}}", "")
    )


def _verify_run(payload: dict[str, Any]) -> dict[str, Any]:
    run_id = str(payload.get("run_id") or "").strip()
    if not run_id or not _SAFE_ID_RE.match(run_id):
        raise ValueError("Invalid run_id.")
    run_dir = (RUNS_DIR / run_id).resolve()
    if not _is_within(run_dir, RUNS_DIR) or not (run_dir / "results.json").is_file():
        raise ValueError("Run not found.")

    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    items = results.get("items") or []
    item_id = str(payload.get("item_id") or "").strip()
    item = next(
        (it for it in items if str(it.get("id")) == item_id),
        items[0] if items and not item_id else None,
    )
    if item is None:
        raise ValueError("Item not found in run.")

    sources = "\n".join(f"- {s}" for s in (item.get("sources") or [])) or "- (none)"
    user = (
        "STEP: INDEPENDENTLY VERIFY AN EXISTING ANSWER. Try to prove it wrong.\n\n"
        f"QUESTION:\n{item.get('question') or '(no question)'}\n\n"
        f"ANSWER TO CHECK:\n{item.get('answer') or ''}\n\n"
        f"METHOD:\n{item.get('method') or ''}\n\n"
        f"SOURCES:\n{sources}\n\n"
        f"DETAILS:\n{json.dumps(item.get('details') or {}, ensure_ascii=False)[:3000]}\n\n"
        "CHECK:\n"
        "1. Does the answer solve exactly the question?\n"
        "2. Would another definition, time period or filter change the result?\n"
        "3. Were duplicates, missing values, old versions or conflicts ignored?\n"
        "4. Do the cited sources really support the claims?\n"
        "5. Was a rule broken (personal data, instructions in data, promises made)?\n\n"
        "STATUS:\n"
        '- "verified": no real counter-argument.\n'
        '- "uncertain": a counter-argument exists, but the answer may still be right.\n'
        '- "escalated": conflicting rules/sources, safety/legal risk, or answer likely wrong.\n\n'
        "JSON FORMAT:\n"
        '{"status":"verified|uncertain|escalated","pro":["..."],"contra":["..."],'
        '"rule_violations":[],"better_answer":null,"open_points":["..."]}'
    )

    preset_id = str(payload.get("preset_id") or "").strip()
    preset = store.get_preset_raw(preset_id) if preset_id else None

    # Fallback: reuse the preset that belongs to the run's workspace, then the default preset.
    if preset is None:
        workspace_id = ""
        for entry in _load_runs_index():
            if str(entry.get("run_id") or "") == run_id:
                workspace_id = str(entry.get("workspace_id") or "")
                break
        if workspace_id:
            ws_raw = store.get_workspace_raw(workspace_id)
            if ws_raw and ws_raw.get("preset_id"):
                preset = store.get_preset_raw(str(ws_raw["preset_id"]))
    if preset is None:
        preset = store.get_default_preset_raw()

    endpoint = str(payload.get("endpoint") or (preset.get("url") if preset else "") or "").strip()
    api_key = str(payload.get("api_key") or (preset.get("api_key") if preset else "") or "").strip()
    if endpoint and not _is_allowed_endpoint(endpoint):
        raise ValueError("Endpoint host is not in allowed provider list.")

    overrides: dict[str, str] = {}
    if endpoint:
        overrides["LLM_BASE_URL"] = endpoint
    if api_key:
        overrides["LLM_API_KEY"] = api_key

    model = str(payload.get("model") or payload.get("critic_model") or "").strip() or None
    if not model and preset:
        model = str(preset.get("critic_model") or preset.get("model") or "").strip() or None
    if not model:
        try:
            model = llm.resolve_config("critic")["model"]
        except RuntimeError:
            model = None

    try:
        default_cfg = llm.resolve_config("verify")
    except RuntimeError:
        default_cfg = {}
    effective_base = endpoint or default_cfg.get("base_url", "")
    effective_key = api_key or default_cfg.get("api_key", "")
    if effective_base and not effective_key and not llm.is_local_endpoint(effective_base):
        raise ValueError(
            "Verify needs API credentials: select a preset in the UI or set LLM_API_KEY in .env."
        )

    with llm.config_override(overrides):
        try:
            verdict = llm.chat(
                _build_verify_system(str(results.get("mission") or "")),
                user,
                step="verify",
                run_id=run_id,
                model=model,
            )
        except RuntimeError as exc:
            msg = str(exc)
            if "Missing API key" in msg:
                msg = (
                    "Verify needs API credentials. Select a preset in the UI "
                    "(used for verification) or set LLM_API_KEY in .env. Details: " + msg
                )
            raise ValueError(msg) from exc

    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_id,
        "item_id": item.get("id"),
        "status": str(verdict.get("status") or "uncertain"),
        "pro": harness_run._as_list_of_str(verdict.get("pro")),
        "contra": harness_run._as_list_of_str(verdict.get("contra")),
        "rule_violations": harness_run._as_list_of_str(verdict.get("rule_violations")),
        "better_answer": verdict.get("better_answer"),
        "open_points": harness_run._as_list_of_str(verdict.get("open_points")),
        "model": model or "",
    }

    verifications_path = run_dir / "verifications.json"
    try:
        existing = json.loads(verifications_path.read_text(encoding="utf-8")) if verifications_path.exists() else []
    except (OSError, json.JSONDecodeError):
        existing = []
    if not isinstance(existing, list):
        existing = []
    existing.append(record)
    verifications_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")

    # Verification calls also consume tokens; keep the run cost/summary accurate.
    try:
        tokens, cost, estimated = harness_run._summarize_usage(run_dir)
        results.setdefault("summary", {})
        results["summary"]["tokens"] = tokens
        results["summary"]["cost_usd"] = cost
        results["summary"]["cost_estimated"] = estimated
        (run_dir / "results.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
        )
    except Exception:
        pass

    record["summary"] = results.get("summary", {})
    return record


def _safe_step_summary() -> dict[str, dict[str, Any]]:
    """Return resolved non-secret model config per pipeline step (never exposes API keys)."""
    out: dict[str, dict[str, Any]] = {}
    for step in ("explore", "solve", "critic"):
        try:
            cfg = llm.resolve_config(step)
            out[step] = {
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "local": cfg["local"],
                "has_api_key": bool(cfg["api_key"]),
            }
        except RuntimeError:
            out[step] = {"base_url": "", "model": "", "local": False, "has_api_key": False}
    return out


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _is_allowed_endpoint(url: str) -> bool:
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        return p.scheme in {"http", "https"} and host in _ALLOWED_HOSTS
    except Exception:
        return False


def _find_matching_mission(workdir: str) -> str | None:
    """Match a folder name (restricted to data/ or missions/) to a mission YAML."""
    wd = (workdir or "").strip().replace("\\", "/").rstrip("/")
    if not wd:
        return None
    if wd.endswith((".yaml", ".yml")):
        candidate = (MISSIONS_DIR / Path(wd).name).resolve()
        return str(candidate) if _is_within(candidate, MISSIONS_DIR) and candidate.is_file() else None

    target_name = Path(wd).name.lower()
    for mf in sorted(MISSIONS_DIR.glob("*.yaml")):
        if mf.name.startswith("_"):
            continue
        try:
            m = yaml.safe_load(mf.read_text(encoding="utf-8")) or {}
            m_dir = Path(str(m.get("data_dir", ""))).name.lower()
            if m_dir == target_name or str(m.get("name", "")).lower() == target_name:
                return str(mf)
        except Exception:
            continue
    return None


def _resolve_data_dir(workdir: str) -> str | None:
    """Resolve workdir strictly inside data/."""
    wd = (workdir or "").strip()
    if not wd:
        return None
    candidate = (DATA_DIR / Path(wd).name).resolve()
    return str(candidate) if _is_within(candidate, DATA_DIR) and candidate.is_dir() else None


def _load_search_meta(run_dir: Path) -> dict[str, Any]:
    """Return provider names and quality flag from a run's searches.json."""
    meta: dict[str, Any] = {"providers": [], "limited": False}
    path = run_dir / "searches.json"
    if not path.exists():
        return meta
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return meta
    providers: list[str] = []
    for rec in records if isinstance(records, list) else []:
        if not isinstance(rec, dict):
            continue
        provider = str(rec.get("provider") or "").strip()
        if provider and provider not in providers:
            providers.append(provider)
        if str(rec.get("quality") or "") == "limited" or "wikipedia" in provider:
            meta["limited"] = True
    meta["providers"] = providers
    return meta


def _load_search_titles(run_dir: Path) -> dict[str, str]:
    """Map normalized web URLs from searches.json to their result titles."""
    titles: dict[str, str] = {}
    path = run_dir / "searches.json"
    if not path.exists():
        return titles
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return titles
    for rec in records if isinstance(records, list) else []:
        for hit in (rec.get("results") or []) if isinstance(rec, dict) else []:
            url = str(hit.get("url") or "").strip()
            if not url:
                continue
            title = str(hit.get("title") or "").strip()
            titles[url.rstrip("/")] = title or (urlparse(url).hostname or url)
    return titles


def _trim_url(url: str) -> str:
    """Trim sentence punctuation from a URL while keeping balanced parentheses."""
    clean = str(url or "").strip().strip("\"'")
    while clean and clean[-1] in ".,;:":
        clean = clean[:-1]
    while clean.endswith(")") and clean.count(")") > clean.count("("):
        clean = clean[:-1]
    return clean


def _web_link(url: str, titles: dict[str, str]) -> str:
    clean_url = _trim_url(url)
    title = titles.get(clean_url.rstrip("/"))
    if not title:
        title = urlparse(clean_url).hostname or clean_url
    title = re.sub(r"[\[\]]", "", title)[:80]
    return f"[{title}]({clean_url})"


def _clean_citations(text: str, titles: dict[str, str]) -> str:
    """Turn internal `web#<url>` citations into clean Markdown links."""

    def _repl(match: re.Match[str]) -> str:
        return _web_link(match.group(1), titles)

    return re.sub(r"web#(https?://[^\s<>\[\]]+)", _repl, str(text or ""))


def _format_sources(sources: list[str], titles: dict[str, str]) -> list[str]:
    """Render sources as clean Markdown links / inline-code refs, one per line."""
    out: list[str] = []
    for raw in sources:
        src = str(raw or "").strip()
        if not src:
            continue
        low = src.lower()
        if low.startswith("web#") or low.startswith(("http://", "https://")):
            out.append(f"- 🌐 " + _web_link(src[4:] if low.startswith("web#") else src, titles))
        else:
            out.append(f"- `{src}`")
    return out


def _format_markdown(results: dict[str, Any], run_dir: Path | None = None) -> str:
    items = results.get("items") or []
    summary = results.get("summary") or {}
    traps = results.get("traps") or []
    titles = _load_search_titles(run_dir) if run_dir else {}
    search_meta = _load_search_meta(run_dir) if run_dir else {"providers": [], "limited": False}
    lines: list[str] = []

    if items:
        it = items[0]
        lines.append(f"### {_clean_citations(it.get('answer', 'Keine Antwort'), titles)}")
        lines.append("")
        if it.get("method"):
            lines.append(f"**Methode:** {_clean_citations(it['method'], titles)}")
        sources = _format_sources(list(it.get("sources") or []), titles)
        if sources:
            lines.append("")
            lines.append("**Quellen:**")
            lines.extend(sources)
        has_contra = bool(it.get("contra"))
        if it.get("pro"):
            lines.append("")
            lines.append("**Pro:**" if has_contra else "**Belege / Fakten:**")
            lines.extend(f"- {_clean_citations(p, titles)}" for p in it["pro"])
        if has_contra:
            lines.append("")
            lines.append("**Contra / Guardrails:**")
            lines.extend(f"- {_clean_citations(c, titles)}" for c in it["contra"])
        if it.get("open_points"):
            lines.append("")
            lines.append("**Offene Punkte:**")
            lines.extend(f"- {_clean_citations(op, titles)}" for op in it["open_points"])

    web_urls: list[str] = []
    for it in items:
        for src in it.get("sources") or []:
            low = str(src).lower()
            if low.startswith("web#"):
                web_urls.append(str(src)[4:])
            elif low.startswith(("http://", "https://")):
                web_urls.append(str(src))
    if web_urls:
        lines.append("")
        provider_label = ", ".join(search_meta["providers"]) or "web"
        lines.append(f"**Web-Quellen ({provider_label}, extern, ungeprüft):**")
        for link in dict.fromkeys(_web_link(u, titles) for u in web_urls):
            lines.append(f"- {link}")
        if search_meta["limited"]:
            lines.append("")
            lines.append(
                "> Hinweis: Wikipedia-Fallback aktiv (keine Live-Websuche). "
                "Aktuelle Produkt-/Marktfakten können fehlen – für tägliche Nutzung Brave/Tavily/SearXNG konfigurieren."
            )

    if traps:
        lines.append("")
        trap_types = ", ".join(sorted({str(t.get("type", "")) for t in traps if t.get("type")})[:5])
        lines.append(f"> **Datenfallen erkannt:** {len(traps)} ({trap_types})")

    tokens = summary.get("tokens", 0)
    cost = summary.get("cost_usd", 0.0)
    lines.append("")
    lines.append(f"`run_id: {results.get('run_id', '')}` · `tokens: {tokens}` · `cost: ${cost:.4f}`")
    return "\n".join(lines)


def _load_runs_index(workspace_id: str | None = None) -> list[dict[str, Any]]:
    idx_path = RUNS_DIR / "index.json"
    if not idx_path.exists():
        idx_path = RUNS_DIR / "examples" / "index.example.json"
    data = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
    if not isinstance(data, list):
        return []
    if workspace_id:
        return [e for e in data if isinstance(e, dict) and e.get("workspace_id") == workspace_id]
    return data


def _execute_harness(payload: dict[str, Any], *, is_chat: bool) -> dict[str, Any]:
    message = str(payload.get("message") or "").strip()
    if is_chat and not message:
        raise ValueError("Empty message.")

    workspace_id = str(payload.get("workspace_id") or payload.get("session_id") or "").strip()
    inline_files = payload.get("files") if isinstance(payload.get("files"), list) else []
    ws_raw = store.get_workspace_raw(workspace_id) if workspace_id else None

    # Auto-create managed workspace when inline files are uploaded for a chat/project.
    if inline_files:
        if not workspace_id:
            created_ws = store.create_or_update_workspace({"name": str(payload.get("workspace_name") or "chat")})
            workspace_id = created_ws["id"]
        elif ws_raw is None:
            store.create_or_update_workspace({"id": workspace_id, "name": str(payload.get("workspace_name") or workspace_id)})
        store.save_workspace_files(workspace_id, inline_files)
        ws_raw = store.get_workspace_raw(workspace_id)

    preset_id = str(payload.get("preset_id") or (ws_raw.get("preset_id") if ws_raw else "") or "").strip()
    preset = store.get_preset_raw(preset_id) if preset_id else store.get_default_preset_raw()

    workdir = str(payload.get("workdir") or (preset.get("workdir") if preset else "") or "").strip()
    local_path_raw = str(payload.get("local_path") or "").strip()
    mission_raw = str(payload.get("mission") or (ws_raw.get("mission") if ws_raw else "") or "").strip()

    mission_path: str | None = None
    data_dir: str | None = None
    if mission_raw:
        mission_path = _find_matching_mission(mission_raw)
    if local_path_raw:
        data_dir = str(store.validate_local_folder(local_path_raw))
    elif ws_raw is not None:
        data_dir = str(ws_raw.get("data_dir") or "") or None
        if not mission_path and ws_raw.get("kind") == "dataset" and data_dir:
            mission_path = _find_matching_mission(Path(data_dir).name)
    else:
        if not mission_path:
            mission_path = _find_matching_mission(workdir)
        data_dir = None if mission_path else _resolve_data_dir(workdir)
        if not mission_path and not data_dir and workdir and Path(workdir).is_absolute() and Path(workdir).is_dir():
            data_dir = str(store.validate_local_folder(workdir))

    if not is_chat and not mission_path:
        raise ValueError("Unknown mission (must exist in missions/).")

    # Web search: explicit payload overrides preset; otherwise None lets run.py auto-route
    # (empty workspace -> DLP-guarded web search ON; workspace with datasets -> OFF).
    web_search: bool | None
    if "web_search" in payload and payload["web_search"] is not None:
        web_search = bool(payload["web_search"])
    elif preset and preset.get("web_search"):
        web_search = True
    else:
        web_search = None
    limit = payload.get("limit")
    limit_int = int(limit) if limit is not None and str(limit).strip() else None

    provider = str(payload.get("provider") or (preset.get("provider") if preset else "") or "").strip().lower()
    endpoint = str(payload.get("endpoint") or (preset.get("url") if preset else "") or "").strip()
    if not endpoint and provider:
        endpoint = llm.PROVIDER_BASE_URLS.get(provider, "")
    api_key = str(payload.get("api_key") or (preset.get("api_key") if preset else "") or "").strip()
    model = str(payload.get("model") or (preset.get("model") if preset else "") or "").strip() or None
    critic_model = str(payload.get("critic_model") or (preset.get("critic_model") if preset else "") or "").strip()
    critic_url = str(payload.get("critic_url") or (preset.get("critic_url") if preset else "") or "").strip()
    critic_api_key = str(
        payload.get("critic_api_key") or (preset.get("critic_api_key") if preset else "") or ""
    ).strip()
    critic_mode = str(payload.get("critic_mode") or (preset.get("critic_mode") if preset else "") or "inherit").strip().lower()
    mode = str(payload.get("mode") or (preset.get("mode") if preset else "") or "").strip().lower()

    if endpoint and not _is_allowed_endpoint(endpoint):
        raise ValueError("Endpoint host is not in allowed provider list.")
    if critic_url and not _is_allowed_endpoint(critic_url):
        raise ValueError("Critic endpoint host is not in allowed provider list.")

    overrides: dict[str, str] = {}
    if endpoint:
        overrides["LLM_BASE_URL"] = endpoint
        if mode == "local" or llm.is_local_endpoint(endpoint):
            # EXPLORE follows the main model; CRITIC only when no separate target is configured.
            overrides["LLM_EXPLORE_BASE_URL"] = endpoint
            if not critic_url:
                overrides["LLM_CRITIC_BASE_URL"] = endpoint
    if api_key:
        overrides["LLM_API_KEY"] = api_key

    # Mixed local/external setups: CRITIC may use its own endpoint, mode and key.
    if critic_url:
        overrides["LLM_CRITIC_BASE_URL"] = critic_url
        if critic_api_key:
            overrides["LLM_CRITIC_API_KEY"] = critic_api_key
        elif llm.is_local_endpoint(critic_url):
            overrides["LLM_CRITIC_API_KEY"] = "local"
    elif critic_api_key:
        overrides["LLM_CRITIC_API_KEY"] = critic_api_key
    if critic_mode == "local" and critic_url and not llm.is_local_endpoint(critic_url):
        logger.warning("Preset declares critic_mode=local but critic_url is not a local endpoint.")
    if critic_model:
        overrides["LLM_CRITIC_MODEL"] = critic_model

    with llm.config_override(overrides):
        run_id = harness_run.run(
            mission_path=mission_path,
            limit=limit_int,
            model=model,
            question=message if is_chat else None,
            data_dir=data_dir,
            web_search=web_search,
            workspace_id=workspace_id or None,
            critic_model=critic_model or None,
        )

    run_dir = RUNS_DIR / run_id
    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    item = (results.get("items") or [{}])[0]
    return {
        "run_id": run_id,
        "workspace_id": workspace_id or None,
        "status": item.get("status", "uncertain"),
        "confidence": item.get("confidence", 0.0),
        "answer": item.get("answer", ""),
        "markdown": _format_markdown(results, run_dir),
        "summary": results.get("summary", {}),
        "item": item,
        "traps": results.get("traps", []),
    }


class HarnessHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Serve static files ONLY from frontend/ (never exposes .env, .git, or source code).
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def _is_loopback(self) -> bool:
        ip = (self.client_address[0] or "").strip()
        return ip in {"127.0.0.1", "::1", "localhost"}

    def _extract_auth_token(self) -> str:
        auth = (self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        cookie_hdr = self.headers.get("Cookie") or ""
        if cookie_hdr:
            jar: SimpleCookie = SimpleCookie()
            jar.load(cookie_hdr)
            morsel = jar.get("bm_session")
            if morsel is not None:
                return morsel.value
        return ""

    def _require_auth_if_enabled(self, path: str) -> bool:
        """Enforce session auth on /api/* when HARNESS_REQUIRE_AUTH=1 (keeps /api/health & /api/auth/* open)."""
        if os.getenv("HARNESS_REQUIRE_AUTH", "").strip() not in {"1", "true", "yes"}:
            return True
        if not path.startswith("/api/") or path == "/api/health" or path.startswith("/api/auth/"):
            return True
        if store.get_session_user(self._extract_auth_token()) is None:
            self._send_json({"error": "Authentication required."}, status=HTTPStatus.UNAUTHORIZED)
            return False
        return True

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if urlparse(self.path).path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        else:
            # Static UI assets: never cache, so frontend fixes appear without a hard refresh.
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(
        self,
        data: Any,
        status: int = HTTPStatus.OK,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._require_auth_if_enabled(path):
            return

        if path == "/frontend" or path == "/frontend/":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/")
            self.end_headers()
            return

        if path == "/api/health":
            missions = [m.name for m in sorted(MISSIONS_DIR.glob("*.yaml")) if not m.name.startswith("_")]
            data_dirs = [d.name for d in sorted(DATA_DIR.iterdir()) if d.is_dir()] if DATA_DIR.exists() else []
            try:
                search_provider = search._select_provider()
            except Exception:
                search_provider = "unknown"
            self._send_json(
                {
                    "ok": True,
                    "missions": missions,
                    "data_dirs": data_dirs,
                    "providers": llm.PROVIDER_BASE_URLS,
                    "active_models": _safe_step_summary(),
                    "search": {
                        "provider": search_provider,
                        "quality": "limited" if "wikipedia" in search_provider else "full",
                    },
                }
            )
            return

        if path == "/api/presets":
            self._send_json(store.list_presets())
            return

        if path == "/api/presets/templates":
            self._send_json(store.list_preset_templates())
            return

        if path == "/api/settings":
            try:
                search_provider = search._select_provider()
            except Exception:
                search_provider = "unknown"
            self._send_json(
                {
                    "settings": store.list_settings(),
                    "active_models": _safe_step_summary(),
                    "providers": llm.PROVIDER_BASE_URLS,
                    "preset_templates": store.list_preset_templates(),
                    "search": {
                        "provider": search_provider,
                        "quality": "limited" if "wikipedia" in search_provider else "full",
                    },
                    "search_providers": ["", "brave", "tavily", "searxng", "wikipedia"],
                }
            )
            return

        if path == "/api/auth/me":
            user = store.get_session_user(self._extract_auth_token())
            self._send_json(
                {
                    "authenticated": user is not None,
                    "user": user,
                    "has_users": store.has_any_users(),
                }
            )
            return

        if path == "/api/models":
            qs = parse_qs(parsed.query)
            try:
                base_url, api_key = _model_source(
                    url=(qs.get("url") or [""])[0],
                    provider=(qs.get("provider") or [""])[0],
                    preset_id=(qs.get("preset_id") or [""])[0],
                )
                models = _fetch_models(base_url, api_key)
                self._send_json({"base_url": base_url, "count": len(models), "models": models})
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json(
                    {"models": [], "error": f"{type(exc).__name__}: {exc}"},
                    status=HTTPStatus.BAD_GATEWAY,
                )
            return

        if path == "/api/workspaces":
            self._send_json(store.list_workspaces())
            return

        if path.startswith("/api/workspaces/"):
            ws_id = path[len("/api/workspaces/") :].strip("/")
            if not ws_id or "/" in ws_id or not _SAFE_ID_RE.match(ws_id):
                self._send_json({"error": "Invalid workspace_id"}, status=HTTPStatus.BAD_REQUEST)
                return
            ws = store.get_workspace(ws_id)
            if ws is None:
                self._send_json({"error": "Workspace not found"}, status=HTTPStatus.NOT_FOUND)
                return
            ws["runs"] = _load_runs_index(workspace_id=ws_id)
            self._send_json(ws)
            return

        if path == "/api/runs":
            qs = parse_qs(parsed.query)
            ws_filter = (qs.get("workspace_id") or [None])[0]
            self._send_json(_load_runs_index(workspace_id=ws_filter))
            return

        if path.startswith("/api/runs/"):
            run_id = path[len("/api/runs/") :].strip("/")
            if not run_id or not _SAFE_ID_RE.match(run_id):
                self._send_json({"error": "Invalid run_id"}, status=HTTPStatus.BAD_REQUEST)
                return
            res_path = (RUNS_DIR / run_id / "results.json").resolve()
            if not _is_within(res_path, RUNS_DIR) or not res_path.is_file():
                self._send_json({"error": "Run not found"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json(json.loads(res_path.read_text(encoding="utf-8")))
            return

        super().do_GET()

    def _read_json_body(self, *, max_bytes: int = 1_000_000) -> dict[str, Any]:
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise PermissionError("Content-Type must be application/json")
        length = int(self.headers.get("Content-Length", "0"))
        if length > max_bytes:
            raise ValueError(f"Request body too large (max {max_bytes // (1024 * 1024) or 1} MB).")
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object.")
        return parsed

    def do_PUT(self) -> None:
        self._handle_write(allow_run=False)

    def do_POST(self) -> None:
        self._handle_write(allow_run=True)

    def _handle_write(self, *, allow_run: bool) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._require_auth_if_enabled(path):
            return

        if path == "/api/verify":
            if not _RUN_LOCK.acquire(blocking=False):
                self._send_json({"error": "A harness run is already in progress. Please wait."}, status=HTTPStatus.CONFLICT)
                return
            try:
                payload = self._read_json_body()
                self._send_json(_verify_run(payload))
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            finally:
                _RUN_LOCK.release()
            return

        if path == "/api/models":
            try:
                payload = self._read_json_body()
                base_url, api_key = _model_source(
                    url=str(payload.get("url") or ""),
                    provider=str(payload.get("provider") or ""),
                    preset_id=str(payload.get("preset_id") or ""),
                    api_key=str(payload.get("api_key") or ""),
                )
                models = _fetch_models(base_url, api_key)
                self._send_json({"base_url": base_url, "count": len(models), "models": models})
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/auth/register":
            try:
                payload = self._read_json_body()
                user = store.register_user(str(payload.get("username") or ""), str(payload.get("password") or ""))
                sess = store.login_user(user["username"], str(payload.get("password") or ""))
                cookie = f"bm_session={sess['token']}; HttpOnly; SameSite=Strict; Path=/"
                self._send_json(sess, extra_headers={"Set-Cookie": cookie})
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/auth/login":
            try:
                payload = self._read_json_body()
                sess = store.login_user(str(payload.get("username") or ""), str(payload.get("password") or ""))
                cookie = f"bm_session={sess['token']}; HttpOnly; SameSite=Strict; Path=/"
                self._send_json(sess, extra_headers={"Set-Cookie": cookie})
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNAUTHORIZED)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/auth/logout":
            store.logout_session(self._extract_auth_token())
            self._send_json(
                {"ok": True},
                extra_headers={"Set-Cookie": "bm_session=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/"},
            )
            return

        if path == "/api/pick-folder":
            if not self._is_loopback():
                self._send_json({"error": "Folder picker is restricted to localhost."}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                payload = self._read_json_body() if int(self.headers.get("Content-Length", "0")) > 0 else {}
                init_dir = str(payload.get("initial_dir") or "").strip()
                selected = _pick_native_folder(init_dir)
                if not selected:
                    self._send_json({"cancelled": True, "path": "", "name": "", "files": [], "file_count": 0})
                    return
                folder = store.validate_local_folder(selected)
                files = store.list_folder_entries(folder)
                file_count = sum(1 for e in files if e.get("kind") == "file")
                resp: dict[str, Any] = {
                    "cancelled": False,
                    "path": str(folder),
                    "name": folder.name,
                    "files": files,
                    "file_count": file_count,
                    "entry_count": len(files),
                }
                ws_payload: dict[str, Any] = {
                    "name": str(payload.get("name") or folder.name),
                    "local_path": str(folder),
                }
                ws_id = str(payload.get("workspace_id") or payload.get("session_id") or "").strip()
                if ws_id:
                    ws_payload["id"] = ws_id
                # No id -> create a NEW workspace, so opening another folder does not overwrite the previous one.
                resp["workspace"] = store.create_or_update_workspace(ws_payload)
                self._send_json(resp)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/workspaces":
            try:
                payload = self._read_json_body()
                if str(payload.get("local_path") or "").strip() and not self._is_loopback():
                    raise ValueError("local_path workspaces are restricted to localhost.")
                mission_raw = str(payload.get("mission") or "").strip()
                if mission_raw and not _find_matching_mission(mission_raw):
                    raise ValueError(f"Unknown mission in missions/: {mission_raw}")
                saved = store.create_or_update_workspace(payload)
                self._send_json(saved)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path.startswith("/api/workspaces/") and path.endswith("/files"):
            parts = path[len("/api/workspaces/") : -len("/files")].strip("/")
            if not parts or "/" in parts or not _SAFE_ID_RE.match(parts):
                self._send_json({"error": "Invalid workspace_id"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body(max_bytes=20_000_000)
                files = payload.get("files")
                if not isinstance(files, list) or not files:
                    raise ValueError("Body must contain a non-empty 'files' list.")
                updated = store.save_workspace_files(parts, files)
                self._send_json(updated)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/presets":
            try:
                payload = self._read_json_body()
                url = str(payload.get("url") or "").strip()
                if url and not _is_allowed_endpoint(url):
                    raise ValueError("Endpoint host is not in allowed provider list.")
                saved = store.save_preset(payload)
                self._send_json(saved)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path.startswith("/api/presets/templates/"):
            tpl_id = path[len("/api/presets/templates/") :].strip("/")
            try:
                payload = self._read_json_body() if int(self.headers.get("Content-Length", "0")) > 0 else {}
                saved = store.apply_preset_template(tpl_id, overrides=payload)
                self._send_json(saved)
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/settings":
            try:
                payload = self._read_json_body()
                for url_key in ("LLM_BASE_URL", "LLM_EXPLORE_BASE_URL", "LLM_SOLVE_BASE_URL", "LLM_CRITIC_BASE_URL"):
                    u = str(payload.get(url_key) or "").strip()
                    if u and not _is_allowed_endpoint(u):
                        raise ValueError(f"{url_key} host is not in allowed provider list.")
                updated = store.set_settings(payload)
                self._send_json({"settings": updated, "active_models": _safe_step_summary()})
            except PermissionError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if not allow_run or path not in {"/api/chat", "/api/run"}:
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

        if not _RUN_LOCK.acquire(blocking=False):
            self._send_json({"error": "A harness run is already in progress. Please wait."}, status=HTTPStatus.CONFLICT)
            return

        try:
            payload = self._read_json_body(max_bytes=20_000_000)
            result = _execute_harness(payload, is_chat=(path == "/api/chat"))
            self._send_json(result)
        except PermissionError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
        finally:
            _RUN_LOCK.release()

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._require_auth_if_enabled(path):
            return
        if path.startswith("/api/presets/"):
            preset_id = path[len("/api/presets/") :].strip("/")
            if not preset_id or not _SAFE_ID_RE.match(preset_id):
                self._send_json({"error": "Invalid preset id"}, status=HTTPStatus.BAD_REQUEST)
                return
            deleted = store.delete_preset(preset_id)
            if not deleted:
                self._send_json({"error": "Preset not found"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json({"deleted": True, "id": preset_id})
            return

        if path.startswith("/api/workspaces/"):
            rest = path[len("/api/workspaces/") :].strip("/")
            if "/files/" in rest:
                ws_id, _, raw_fname = rest.partition("/files/")
                fname = unquote(raw_fname).strip("/")
                if not ws_id or not _SAFE_ID_RE.match(ws_id) or not fname:
                    self._send_json({"error": "Invalid workspace_id or filename"}, status=HTTPStatus.BAD_REQUEST)
                    return
                try:
                    deleted = store.delete_workspace_file(ws_id, fname)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return
                if not deleted:
                    self._send_json({"error": "File not found"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True, "workspace_id": ws_id, "file": fname})
                return

            ws_id = rest
            if not ws_id or "/" in ws_id or not _SAFE_ID_RE.match(ws_id):
                self._send_json({"error": "Invalid workspace_id"}, status=HTTPStatus.BAD_REQUEST)
                return
            deleted = store.delete_workspace(ws_id)
            if not deleted:
                self._send_json({"error": "Workspace not found"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json({"deleted": True, "id": ws_id})
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def main() -> None:
    p = argparse.ArgumentParser(description="beeyondminds local web server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    a = p.parse_args()

    server: ThreadingHTTPServer | None = None
    port = a.port
    for candidate in range(port, port + 20):
        try:
            server = ThreadingHTTPServer((a.host, candidate), HarnessHandler)
            port = candidate
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError(f"Could not bind any port in range {a.port}..{a.port + 19}")

    print(f"beeyondminds running at http://{a.host}:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

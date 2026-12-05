"""Minimal MCP (Model Context Protocol) server for VS Code / Cursor / Claude – owner: Nicolas.

Exposes the harness as tools over stdio so AI coding agents can run missions and
inspect results directly against the open workspace folder.

Run manually:
  python harness/mcp_server.py

VS Code: see .vscode/mcp.json (MCP support) or use the tasks in .vscode/tasks.json.
Protocol: JSON-RPC 2.0, newline-delimited, stdout = protocol only, stderr = logs.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent
MISSIONS_DIR = REPO_ROOT / "missions"
RUNS_DIR = REPO_ROOT / "runs"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import llm  # noqa: E402
import run as harness_run  # noqa: E402
import store  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "beeyondminds-harness", "version": "1.0.0"}


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _send(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(msg_id: Any, result: dict[str, Any]) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def _error(msg_id: Any, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _resolve_mission(name: str) -> str:
    raw = str(name or "").strip()
    if not raw:
        raise ValueError("Missing 'mission' (e.g. demo_expense_audit).")
    candidate = Path(raw)
    if candidate.suffix in {".yaml", ".yml"}:
        path = candidate if candidate.is_absolute() else (REPO_ROOT / candidate)
    else:
        path = MISSIONS_DIR / f"{Path(raw).stem}.yaml"
    path = path.resolve()
    if not path.is_file():
        available = sorted(p.stem for p in MISSIONS_DIR.glob("*.yaml") if not p.name.startswith("_"))
        raise ValueError(f"Unknown mission '{name}'. Available: {', '.join(available)}")
    return str(path)


def _find_preset(ref: str) -> dict[str, Any]:
    """Resolve a stored preset by exact id or case-insensitive name substring."""
    raw = str(ref or "").strip()
    if not raw:
        raise ValueError("Missing 'preset'.")
    exact = store.get_preset_raw(raw)
    if exact is not None:
        return exact
    needle = raw.lower()
    for item in store.list_presets():
        if needle in str(item.get("name", "")).lower() or item.get("id") == raw:
            found = store.get_preset_raw(str(item["id"]))
            if found is not None:
                return found
    available = ", ".join(p.get("name", p.get("id", "")) for p in store.list_presets()) or "none"
    raise ValueError(f"Unknown preset '{ref}'. Available: {available}")


def _preset_overrides(preset: dict[str, Any] | None) -> dict[str, str]:
    """Build non-destructive LLM config overrides for a stored preset."""
    if not preset:
        return {}
    overrides: dict[str, str] = {}
    url = str(preset.get("url") or "").strip()
    api_key = str(preset.get("api_key") or "").strip()
    critic_url = str(preset.get("critic_url") or "").strip()
    critic_key = str(preset.get("critic_api_key") or "").strip()

    if url:
        overrides["LLM_BASE_URL"] = url
        if str(preset.get("mode") or "").lower() == "local" or llm.is_local_endpoint(url):
            overrides["LLM_EXPLORE_BASE_URL"] = url
            if not critic_url:
                overrides["LLM_CRITIC_BASE_URL"] = url
    if api_key:
        overrides["LLM_API_KEY"] = api_key
    if critic_url:
        overrides["LLM_CRITIC_BASE_URL"] = critic_url
        if critic_key:
            overrides["LLM_CRITIC_API_KEY"] = critic_key
        elif llm.is_local_endpoint(critic_url):
            overrides["LLM_CRITIC_API_KEY"] = "local"
    elif critic_key:
        overrides["LLM_CRITIC_API_KEY"] = critic_key
    if preset.get("critic_model"):
        overrides["LLM_CRITIC_MODEL"] = str(preset["critic_model"])
    return overrides


def _preset_summary(preset: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": preset.get("id"),
        "name": preset.get("name"),
        "url": preset.get("url"),
        "model": preset.get("model"),
        "mode": preset.get("mode"),
        "critic_model": preset.get("critic_model"),
        "critic_url": preset.get("critic_url"),
        "critic_mode": preset.get("critic_mode"),
        "has_api_key": bool(preset.get("api_key")),
        "has_critic_api_key": bool(preset.get("critic_api_key")),
    }


def _summarize(run_id: str, limit_items: int = 5) -> dict[str, Any]:
    results_path = RUNS_DIR / run_id / "results.json"
    data = json.loads(results_path.read_text(encoding="utf-8"))
    items = []
    for it in (data.get("items") or [])[:limit_items]:
        items.append(
            {
                "id": it.get("id"),
                "status": it.get("status"),
                "confidence": it.get("confidence"),
                "answer": it.get("answer"),
                "sources": it.get("sources"),
                "open_points": it.get("open_points"),
            }
        )
    return {
        "run_id": run_id,
        "mission": data.get("mission"),
        "summary": data.get("summary"),
        "items": items,
        "traps": (data.get("traps") or [])[:15],
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_presets",
        "description": "List stored model presets (endpoint, model, critic model). API keys are masked.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_preset_templates",
        "description": "List 1-click default templates (OpenRouter, Anthropic, Gemini, DeepSeek, Groq, Mistral, local servers).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "apply_preset_template",
        "description": "Create or update a stored preset from a 1-click template, optionally with an API key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "template_id": {"type": "string"},
                "name": {"type": "string"},
                "api_key": {"type": "string"},
                "is_default": {"type": "boolean"},
            },
            "required": ["template_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_missions",
        "description": "List available mission configurations and built-in datasets.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_models",
        "description": "List models exposed by a preset, provider or custom endpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "description": "Preset name or id"},
                "provider": {"type": "string", "description": "e.g. anthropic, openrouter, google, groq, ollama"},
                "url": {"type": "string", "description": "OpenAI-compatible base URL"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "run_mission",
        "description": "Run a harness mission with an optional stored preset and return summary, items, traps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mission": {"type": "string", "description": "Mission name or path, e.g. demo_expense_audit"},
                "preset": {"type": "string", "description": "Stored preset name or id (endpoint/key/model/critic)"},
                "limit": {"type": "integer", "minimum": 1, "description": "Max items per task"},
                "model": {"type": "string", "description": "Optional model override"},
                "critic_model": {"type": "string", "description": "Optional critic model override"},
                "web_search": {"type": "boolean", "description": "Enable DLP-guarded web search"},
            },
            "required": ["mission"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ask_data",
        "description": "Ask an ad-hoc question against a data folder (or chat) using an optional preset.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "preset": {"type": "string", "description": "Stored preset name or id"},
                "data_dir": {"type": "string", "description": "Folder path or name inside data/"},
                "limit": {"type": "integer", "minimum": 1},
                "web_search": {"type": "boolean"},
            },
            "required": ["question"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_runs",
        "description": "List previous harness runs from runs/index.json.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_run",
        "description": "Return the consolidated results.json of one run.",
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "string"}},
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "verify_run",
        "description": "Re-verify an existing answer with the CRITIC model and return a second verdict.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "item_id": {"type": "string"},
                "preset": {"type": "string", "description": "Optional stored preset for the critic endpoint/model"},
                "model": {"type": "string"},
            },
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
]


def _tool_list_presets(_args: dict[str, Any]) -> dict[str, Any]:
    return {
        "presets": store.list_presets(),
        "templates": store.list_preset_templates(),
    }


def _tool_list_preset_templates(_args: dict[str, Any]) -> dict[str, Any]:
    return {"templates": store.list_preset_templates()}


def _tool_apply_preset_template(args: dict[str, Any]) -> dict[str, Any]:
    template_id = str(args.get("template_id") or "").strip()
    overrides = {
        k: args[k]
        for k in ("name", "api_key", "is_default")
        if k in args and args[k] is not None
    }
    return store.apply_preset_template(template_id, overrides=overrides)


def _tool_list_models(args: dict[str, Any]) -> dict[str, Any]:
    from server import _fetch_models  # local import keeps MCP startup light

    preset = _find_preset(str(args.get("preset"))) if args.get("preset") else None
    provider = str(args.get("provider") or "").strip().lower()
    base_url = (
        str(args.get("url") or "").strip()
        or (preset.get("url") if preset else "")
        or llm.PROVIDER_BASE_URLS.get(provider, "")
    )
    if not base_url:
        base_url = llm.resolve_config("solve")["base_url"]
    api_key = (
        (preset.get("api_key") if preset else "")
        or os.getenv("LLM_API_KEY")
        or store.get_setting("LLM_API_KEY")
        or ("local" if llm.is_local_endpoint(base_url) else "")
    )
    models = _fetch_models(base_url, str(api_key))
    return {"base_url": base_url, "count": len(models), "models": models[:300]}


def _tool_list_missions(_args: dict[str, Any]) -> dict[str, Any]:
    missions = []
    for path in sorted(MISSIONS_DIR.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        missions.append({"name": path.stem, "path": str(path)})
    data_dirs = sorted(d.name for d in (REPO_ROOT / "data").iterdir() if d.is_dir())
    return {"missions": missions, "data_dirs": data_dirs}


def _has_dataset(data_dir: Path) -> bool:
    try:
        if not data_dir.is_dir():
            return False
        return any(
            p.suffix.lower() in {".csv", ".json", ".txt", ".md"}
            for p in data_dir.iterdir()
            if p.is_file()
        )
    except OSError:
        return False


def _tool_run_mission(args: dict[str, Any]) -> dict[str, Any]:
    mission_path = _resolve_mission(str(args.get("mission") or ""))
    preset = _find_preset(str(args.get("preset"))) if args.get("preset") else None
    limit = args.get("limit")
    model = str(args.get("model") or (preset.get("model") if preset else "") or "") or None
    critic_model = str(
        args.get("critic_model") or (preset.get("critic_model") if preset else "") or ""
    ) or None
    with llm.config_override(_preset_overrides(preset)):
        run_id = harness_run.run(
            mission_path=mission_path,
            limit=int(limit) if limit else None,
            model=model,
            critic_model=critic_model,
            web_search=bool(args["web_search"]) if "web_search" in args else None,
        )
    result = _summarize(run_id)
    if preset:
        result["preset"] = _preset_summary(preset)
    return result


def _tool_ask_data(args: dict[str, Any]) -> dict[str, Any]:
    question = str(args.get("question") or "").strip()
    if not question:
        raise ValueError("Missing 'question'.")
    preset = _find_preset(str(args.get("preset"))) if args.get("preset") else None
    data_dir = str(args.get("data_dir") or "").strip()
    resolved = None
    if data_dir:
        candidate = Path(data_dir)
        if not candidate.is_absolute():
            candidate = (REPO_ROOT / "data" / data_dir).resolve()
        resolved = str(candidate) if candidate.is_dir() else None
    limit = args.get("limit")
    model = (str(preset.get("model") or "") or None) if preset else None
    critic_model = (str(preset.get("critic_model") or "") or None) if preset else None
    with llm.config_override(_preset_overrides(preset)):
        run_id = harness_run.run(
            question=question,
            data_dir=resolved,
            limit=int(limit) if limit else None,
            model=model,
            critic_model=critic_model,
            web_search=bool(args["web_search"]) if "web_search" in args else None,
        )
    result = _summarize(run_id)
    result["mode"] = "dataset" if resolved and _has_dataset(Path(resolved)) else "chat"
    if preset:
        result["preset"] = _preset_summary(preset)
    return result


def _tool_list_runs(_args: dict[str, Any]) -> dict[str, Any]:
    index_path = RUNS_DIR / "index.json"
    if not index_path.exists():
        return {"runs": []}
    return {"runs": json.loads(index_path.read_text(encoding="utf-8"))}


def _tool_get_run(args: dict[str, Any]) -> dict[str, Any]:
    run_id = str(args.get("run_id") or "").strip()
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        raise ValueError("Invalid run_id.")
    path = (RUNS_DIR / run_id / "results.json").resolve()
    if not path.is_file() or RUNS_DIR.resolve() not in path.parents:
        raise ValueError(f"Run not found: {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _tool_verify_run(args: dict[str, Any]) -> dict[str, Any]:
    from server import _verify_run  # local import keeps MCP startup light

    payload: dict[str, Any] = {
        "run_id": str(args.get("run_id") or "").strip(),
        "item_id": str(args.get("item_id") or "").strip(),
    }
    if args.get("preset"):
        preset = _find_preset(str(args["preset"]))
        payload["preset_id"] = preset["id"]
        payload["model"] = args.get("model") or preset.get("critic_model") or preset.get("model")
    elif args.get("model"):
        payload["model"] = args["model"]
    return _verify_run(payload)


TOOL_HANDLERS = {
    "list_presets": _tool_list_presets,
    "list_preset_templates": _tool_list_preset_templates,
    "apply_preset_template": _tool_apply_preset_template,
    "list_missions": _tool_list_missions,
    "list_models": _tool_list_models,
    "run_mission": _tool_run_mission,
    "ask_data": _tool_ask_data,
    "list_runs": _tool_list_runs,
    "get_run": _tool_get_run,
    "verify_run": _tool_verify_run,
}


def _handle_call(msg_id: Any, params: dict[str, Any]) -> None:
    name = str(params.get("name") or "")
    args = params.get("arguments") or {}
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        _error(msg_id, -32602, f"Unknown tool: {name}")
        return
    try:
        result = handler(args if isinstance(args, dict) else {})
        text = json.dumps(result, indent=2, ensure_ascii=False)
        _result(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
    except Exception as exc:  # noqa: BLE001
        _log(f"tool {name} failed: {exc}")
        _result(
            msg_id,
            {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True},
        )


def main() -> None:
    # MCP stdio is UTF-8; Windows otherwise defaults to cp1252 for pipes.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    _log("beeyondminds MCP server ready (stdio)")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _log(f"invalid JSON: {line[:200]}")
            continue

        method = str(msg.get("method") or "")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        if method == "initialize":
            _result(
                msg_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )
        elif method in {"notifications/initialized", "initialized"}:
            continue
        elif method == "ping":
            _result(msg_id, {})
        elif method == "tools/list":
            _result(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            _handle_call(msg_id, params if isinstance(params, dict) else {})
        elif method in {"resources/list", "prompts/list"}:
            _result(msg_id, {method.split("/")[0]: []})
        else:
            if msg_id is not None:
                _error(msg_id, -32601, f"Method not found: {method}")


if __name__ == "__main__":
    main()

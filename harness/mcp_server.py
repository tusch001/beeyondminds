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
import sys
from pathlib import Path
from typing import Any

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parent
MISSIONS_DIR = REPO_ROOT / "missions"
RUNS_DIR = REPO_ROOT / "runs"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import run as harness_run  # noqa: E402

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
        "name": "list_missions",
        "description": "List available mission configurations and built-in datasets.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "run_mission",
        "description": "Run a harness mission and return summary, items, traps and open questions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mission": {"type": "string", "description": "Mission name or path, e.g. demo_expense_audit"},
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
        "description": "Ask an ad-hoc question against a local data folder (no mission file needed).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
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
]


def _tool_list_missions(_args: dict[str, Any]) -> dict[str, Any]:
    missions = []
    for path in sorted(MISSIONS_DIR.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        missions.append({"name": path.stem, "path": str(path)})
    data_dirs = sorted(d.name for d in (REPO_ROOT / "data").iterdir() if d.is_dir())
    return {"missions": missions, "data_dirs": data_dirs}


def _tool_run_mission(args: dict[str, Any]) -> dict[str, Any]:
    mission_path = _resolve_mission(str(args.get("mission") or ""))
    limit = args.get("limit")
    run_id = harness_run.run(
        mission_path=mission_path,
        limit=int(limit) if limit else None,
        model=str(args.get("model") or "") or None,
        critic_model=str(args.get("critic_model") or "") or None,
        web_search=bool(args["web_search"]) if "web_search" in args else None,
    )
    return _summarize(run_id)


def _tool_ask_data(args: dict[str, Any]) -> dict[str, Any]:
    question = str(args.get("question") or "").strip()
    if not question:
        raise ValueError("Missing 'question'.")
    data_dir = str(args.get("data_dir") or "").strip()
    resolved = None
    if data_dir:
        candidate = Path(data_dir)
        if not candidate.is_absolute():
            candidate = (REPO_ROOT / "data" / data_dir).resolve()
        resolved = str(candidate) if candidate.is_dir() else None
    limit = args.get("limit")
    run_id = harness_run.run(
        question=question,
        data_dir=resolved,
        limit=int(limit) if limit else None,
        web_search=bool(args["web_search"]) if "web_search" in args else None,
    )
    return _summarize(run_id)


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


TOOL_HANDLERS = {
    "list_missions": _tool_list_missions,
    "run_mission": _tool_run_mission,
    "ask_data": _tool_ask_data,
    "list_runs": _tool_list_runs,
    "get_run": _tool_get_run,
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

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
import os
import re
import sys
import threading
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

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

_RUN_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ALLOWED_HOSTS = {
    (urlparse(u).hostname or "").lower()
    for u in llm.PROVIDER_BASE_URLS.values()
} | {"localhost", "127.0.0.1", "::1"}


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


def _format_markdown(results: dict[str, Any]) -> str:
    items = results.get("items") or []
    summary = results.get("summary") or {}
    traps = results.get("traps") or []
    lines: list[str] = []

    if items:
        it = items[0]
        lines.append(f"### {it.get('answer', 'Keine Antwort')}")
        lines.append("")
        if it.get("method"):
            lines.append(f"**Methode:** {it['method']}")
        if it.get("sources"):
            lines.append("**Quellen:** " + ", ".join(f"`{s}`" for s in it["sources"]))
        has_contra = bool(it.get("contra"))
        if it.get("pro"):
            lines.append("")
            lines.append("**Pro:**" if has_contra else "**Belege / Fakten:**")
            lines.extend(f"- {p}" for p in it["pro"])
        if has_contra:
            lines.append("")
            lines.append("**Contra / Guardrails:**")
            lines.extend(f"- {c}" for c in it["contra"])
        if it.get("open_points"):
            lines.append("")
            lines.append("**Offene Punkte:**")
            lines.extend(f"- {op}" for op in it["open_points"])

    if traps:
        lines.append("")
        trap_types = ", ".join(sorted({str(t.get("type", "")) for t in traps if t.get("type")})[:5])
        lines.append(f"> **Datenfallen erkannt:** {len(traps)} ({trap_types})")

    tokens = summary.get("tokens", 0)
    cost = summary.get("cost_usd", 0.0)
    lines.append("")
    lines.append(f"`run_id: {results.get('run_id', '')}` · `tokens: {tokens}` · `cost: ${cost:.4f}`")
    return "\n".join(lines)


def _execute_harness(payload: dict[str, Any], *, is_chat: bool) -> dict[str, Any]:
    message = str(payload.get("message") or "").strip()
    if is_chat and not message:
        raise ValueError("Empty message.")

    workdir = str(payload.get("workdir") or "").strip()
    mission_raw = str(payload.get("mission") or "").strip()
    mission_path = _find_matching_mission(mission_raw) if mission_raw else _find_matching_mission(workdir)
    data_dir = None if mission_path else _resolve_data_dir(workdir)

    if not is_chat and not mission_path:
        raise ValueError("Unknown mission (must exist in missions/).")

    # Web search is strictly opt-in (never auto-enabled).
    web_search = bool(payload.get("web_search", False))
    limit = payload.get("limit")
    limit_int = int(limit) if limit is not None and str(limit).strip() else None

    endpoint = str(payload.get("endpoint") or "").strip()
    api_key = str(payload.get("api_key") or "").strip()
    model = str(payload.get("model") or "").strip() or None
    mode = str(payload.get("mode") or "").strip().lower()

    if endpoint and not _is_allowed_endpoint(endpoint):
        raise ValueError("Endpoint host is not in allowed provider list.")

    overrides: dict[str, str] = {}
    if endpoint:
        overrides["LLM_BASE_URL"] = endpoint
        if mode == "local" or llm.is_local_endpoint(endpoint):
            # Ensure CRITIC / EXPLORE also stay local when local mode is selected.
            overrides["LLM_CRITIC_BASE_URL"] = endpoint
            overrides["LLM_EXPLORE_BASE_URL"] = endpoint
    if api_key:
        overrides["LLM_API_KEY"] = api_key

    saved_env = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
            os.environ[k] = v
        run_id = harness_run.run(
            mission_path=mission_path,
            limit=limit_int,
            model=model,
            question=message if is_chat else None,
            data_dir=data_dir,
            web_search=web_search,
        )
    finally:
        for k, old in saved_env.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old

    results = json.loads((RUNS_DIR / run_id / "results.json").read_text(encoding="utf-8"))
    item = (results.get("items") or [{}])[0]
    return {
        "run_id": run_id,
        "status": item.get("status", "uncertain"),
        "confidence": item.get("confidence", 0.0),
        "answer": item.get("answer", ""),
        "markdown": _format_markdown(results),
        "summary": results.get("summary", {}),
        "item": item,
        "traps": results.get("traps", []),
    }


class HarnessHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Serve static files ONLY from frontend/ (never exposes .env, .git, or source code).
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/frontend" or path == "/frontend/":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/")
            self.end_headers()
            return

        if path == "/api/health":
            missions = [m.name for m in sorted(MISSIONS_DIR.glob("*.yaml")) if not m.name.startswith("_")]
            data_dirs = [d.name for d in sorted(DATA_DIR.iterdir()) if d.is_dir()] if DATA_DIR.exists() else []
            self._send_json({"ok": True, "missions": missions, "data_dirs": data_dirs})
            return

        if path == "/api/runs":
            idx_path = RUNS_DIR / "index.json"
            if not idx_path.exists():
                idx_path = RUNS_DIR / "examples" / "index.example.json"
            data = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else []
            self._send_json(data)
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

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path not in {"/api/chat", "/api/run"}:
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json({"error": "Content-Type must be application/json"}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return

        if not _RUN_LOCK.acquire(blocking=False):
            self._send_json({"error": "A harness run is already in progress. Please wait."}, status=HTTPStatus.CONFLICT)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw)
            result = _execute_harness(payload, is_chat=(parsed.path == "/api/chat"))
            self._send_json(result)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
        finally:
            _RUN_LOCK.release()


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

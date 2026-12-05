"""Lightweight SQLite backend store for presets, model configs & API keys – owner: Nicolas.

Uses Python stdlib sqlite3 (zero extra dependencies, WAL mode for fast concurrent reads).
Database file defaults to runs/config.db (already gitignored via runs/*).
Security: API keys and secret settings are NEVER returned in plaintext by public helpers.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEFAULT_DB_PATH = REPO_ROOT / "runs" / "config.db"

_DB_LOCK = threading.RLock()
_SECRET_KEY_TOKENS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
_SAFE_WS_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_BLOCKED_LINK_PARTS = frozenset({".git", ".ssh", ".gnupg", ".aws", "system32", "windows"})
_SKIP_LIST_DIRS = frozenset(
    {".git", ".svn", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__", ".idea", ".vscode", "dist", "build"}
)
MAX_LISTED_ENTRIES = 250
ALLOWED_UPLOAD_EXTS = frozenset({".csv", ".json", ".txt", ".md"})
MAX_UPLOAD_FILE_BYTES = 10 * 1024 * 1024
MAX_WORKSPACE_BYTES = 50 * 1024 * 1024
AUTH_SESSION_TTL_MS = 7 * 24 * 60 * 60 * 1000

# Machine-agnostic 1-click default templates for cloud routers and local OpenAI-compatible servers.
PRESET_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "openrouter-default",
        "label": "OpenRouter (Router)",
        "badge": "Cloud",
        "name": "OpenRouter",
        "provider": "openrouter",
        "url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-2.5-flash-lite",
        "critic_model": "openai/gpt-4o-mini",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "deepseek-direct",
        "label": "DeepSeek API",
        "badge": "Cloud",
        "name": "DeepSeek",
        "provider": "deepseek",
        "url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "openai-direct",
        "label": "OpenAI API",
        "badge": "Cloud",
        "name": "OpenAI",
        "provider": "openai",
        "url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "anthropic-direct",
        "label": "Anthropic Claude",
        "badge": "Cloud",
        "name": "Anthropic – Claude",
        "provider": "anthropic",
        "url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-5",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "google-direct",
        "label": "Google Gemini",
        "badge": "Cloud",
        "name": "Google – Gemini",
        "provider": "google",
        "url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "groq-direct",
        "label": "Groq",
        "badge": "Cloud",
        "name": "Groq",
        "provider": "groq",
        "url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "mistral-direct",
        "label": "Mistral",
        "badge": "Cloud",
        "name": "Mistral",
        "provider": "mistral",
        "url": "https://api.mistral.ai/v1",
        "model": "mistral-large-latest",
        "critic_model": "",
        "mode": "external",
        "needs_key": True,
    },
    {
        "id": "local-llamacpp",
        "label": "llama.cpp (:8080)",
        "badge": "Lokal",
        "name": "Lokal – llama.cpp",
        "provider": "llamacpp",
        "url": "http://localhost:8080/v1",
        "model": "local-model",
        "critic_model": "",
        "mode": "local",
        "needs_key": False,
    },
    {
        "id": "local-ollama",
        "label": "Ollama (:11434)",
        "badge": "Lokal",
        "name": "Lokal – Ollama",
        "provider": "ollama",
        "url": "http://localhost:11434/v1",
        "model": "qwen2.5:7b",
        "critic_model": "",
        "mode": "local",
        "needs_key": False,
    },
    {
        "id": "local-lmstudio",
        "label": "LM Studio (:1234)",
        "badge": "Lokal",
        "name": "Lokal – LM Studio",
        "provider": "lmstudio",
        "url": "http://localhost:1234/v1",
        "model": "local-model",
        "critic_model": "",
        "mode": "local",
        "needs_key": False,
    },
)


def _db_path() -> Path:
    custom = os.getenv("HARNESS_DB_PATH", "").strip()
    return Path(custom) if custom else DEFAULT_DB_PATH


def workspaces_root() -> Path:
    """Managed per-chat/project workspaces live next to config.db (inside runs/, gitignored)."""
    return _db_path().resolve().parent / "workspaces"


def _is_secret_key(key: str) -> bool:
    upper = key.upper()
    return any(tok in upper for tok in _SECRET_KEY_TOKENS)


def mask_secret(value: str) -> str:
    """Return a non-reversible masked preview of a secret (never leaks full key)."""
    v = (value or "").strip()
    if not v:
        return ""
    if len(v) <= 8:
        return "••••"
    return f"{v[:4]}…{v[-4:]}"


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if they do not exist yet."""
    with _DB_LOCK, _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS presets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                critic_model TEXT NOT NULL DEFAULT '',
                critic_url TEXT NOT NULL DEFAULT '',
                critic_api_key TEXT NOT NULL DEFAULT '',
                critic_mode TEXT NOT NULL DEFAULT 'inherit',
                api_key TEXT NOT NULL DEFAULT '',
                workdir TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL DEFAULT 'local',
                web_search INTEGER NOT NULL DEFAULT 0,
                is_default INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '',
                is_secret INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'managed',
                data_dir TEXT NOT NULL DEFAULT '',
                mission TEXT NOT NULL DEFAULT '',
                preset_id TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                pw_salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_presets_updated ON presets(updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_workspaces_updated ON workspaces(updated_at DESC);
            """
        )
        # Lightweight in-place migration for existing databases.
        existing_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(presets)")}
        for col, ddl in (
            ("critic_url", "TEXT NOT NULL DEFAULT ''"),
            ("critic_api_key", "TEXT NOT NULL DEFAULT ''"),
            ("critic_mode", "TEXT NOT NULL DEFAULT 'inherit'"),
        ):
            if col not in existing_cols:
                conn.execute(f"ALTER TABLE presets ADD COLUMN {col} {ddl}")


def _public_preset(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    raw_key = str(d.pop("api_key", "") or "")
    raw_critic_key = str(d.pop("critic_api_key", "") or "")
    return {
        "id": d["id"],
        "name": d["name"],
        "provider": d["provider"],
        "url": d["url"],
        "model": d["model"],
        "critic_model": d["critic_model"],
        "critic_url": d.get("critic_url", ""),
        "critic_mode": d.get("critic_mode", "inherit"),
        "workdir": d["workdir"],
        "mode": d["mode"],
        "web_search": bool(d["web_search"]),
        "is_default": bool(d["is_default"]),
        "has_api_key": bool(raw_key),
        "api_key_masked": mask_secret(raw_key),
        "has_critic_api_key": bool(raw_critic_key),
        "critic_api_key_masked": mask_secret(raw_critic_key),
        "updated_at": int(d["updated_at"]),
    }


def list_preset_templates() -> list[dict[str, Any]]:
    """Return curated 1-click default templates for routers and local servers."""
    return [dict(tpl) for tpl in PRESET_TEMPLATES]


def apply_preset_template(template_id: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create/update a preset in SQLite from a curated 1-click template."""
    tid = str(template_id or "").strip().lower()
    match = next((t for t in PRESET_TEMPLATES if t["id"] == tid), None)
    if match is None:
        raise ValueError(f"Unknown preset template: {template_id}")
    payload: dict[str, Any] = {
        "id": f"tpl-{match['id']}",
        "name": match["name"],
        "provider": match["provider"],
        "url": match["url"],
        "model": match["model"],
        "critic_model": match["critic_model"],
        "critic_url": match.get("critic_url", ""),
        "critic_mode": match.get("critic_mode", "inherit"),
        "mode": match["mode"],
    }
    if overrides:
        for k in (
            "name", "model", "critic_model", "critic_url", "critic_mode",
            "api_key", "apiKey", "critic_api_key", "workdir", "web_search", "is_default",
        ):
            if k in overrides and overrides[k] is not None:
                payload[k] = overrides[k]
    return save_preset(payload)


def list_presets() -> list[dict[str, Any]]:
    """Return all saved presets with API keys masked (safe for frontend API)."""
    init_db()
    with _DB_LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM presets ORDER BY is_default DESC, updated_at DESC"
        ).fetchall()
    return [_public_preset(r) for r in rows]


def get_preset_raw(preset_id: str) -> dict[str, Any] | None:
    """Internal backend helper returning full preset including api_key (never expose to HTTP)."""
    init_db()
    pid = str(preset_id or "").strip()
    if not pid:
        return None
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM presets WHERE id = ?", (pid,)).fetchone()
    return dict(row) if row else None


def get_default_preset_raw() -> dict[str, Any] | None:
    """Internal backend helper returning the default preset if one is marked."""
    init_db()
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT * FROM presets WHERE is_default = 1 ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def save_preset(payload: dict[str, Any]) -> dict[str, Any]:
    """Create or update a preset. Preserves existing api_key if omitted on update."""
    init_db()
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("Preset 'name' is required.")

    pid = str(payload.get("id") or "").strip() or str(uuid.uuid4())
    provider = str(payload.get("provider") or "").strip().lower()
    url = str(payload.get("url") or "").strip()
    model = str(payload.get("model") or "").strip()
    critic_model = str(payload.get("critic_model") or "").strip()
    critic_url = str(payload.get("critic_url") or "").strip()
    critic_mode = str(payload.get("critic_mode") or "inherit").strip().lower()
    if critic_mode not in {"inherit", "local", "external"}:
        critic_mode = "inherit"
    workdir = str(payload.get("workdir") or "").strip()
    mode = "external" if str(payload.get("mode") or "").strip().lower() == "external" else "local"
    web_search = 1 if payload.get("web_search") else 0
    is_default = 1 if payload.get("is_default") else 0
    now_ms = int(time.time() * 1000)

    # Accept both snake_case (api_key) and camelCase (apiKey) for frontend compatibility.
    incoming_key = payload.get("api_key")
    if incoming_key is None:
        incoming_key = payload.get("apiKey")
    clear_key = bool(payload.get("clear_api_key", False))

    incoming_critic_key = payload.get("critic_api_key")
    if incoming_critic_key is None:
        incoming_critic_key = payload.get("criticApiKey")
    clear_critic_key = bool(payload.get("clear_critic_api_key", False))

    with _DB_LOCK, _connect() as conn:
        existing = conn.execute(
            "SELECT api_key, critic_api_key FROM presets WHERE id = ?", (pid,)
        ).fetchone()
        if clear_key:
            api_key = ""
        elif incoming_key is not None and str(incoming_key).strip():
            api_key = str(incoming_key).strip()
        elif existing is not None:
            api_key = str(existing["api_key"] or "")
        else:
            api_key = ""

        if clear_critic_key:
            critic_api_key = ""
        elif incoming_critic_key is not None and str(incoming_critic_key).strip():
            critic_api_key = str(incoming_critic_key).strip()
        elif existing is not None:
            critic_api_key = str(existing["critic_api_key"] or "")
        else:
            critic_api_key = ""

        if is_default:
            conn.execute("UPDATE presets SET is_default = 0 WHERE id != ?", (pid,))

        conn.execute(
            """
            INSERT INTO presets (
                id, name, provider, url, model, critic_model,
                critic_url, critic_api_key, critic_mode, api_key,
                workdir, mode, web_search, is_default, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                provider = excluded.provider,
                url = excluded.url,
                model = excluded.model,
                critic_model = excluded.critic_model,
                critic_url = excluded.critic_url,
                critic_api_key = excluded.critic_api_key,
                critic_mode = excluded.critic_mode,
                api_key = excluded.api_key,
                workdir = excluded.workdir,
                mode = excluded.mode,
                web_search = excluded.web_search,
                is_default = excluded.is_default,
                updated_at = excluded.updated_at
            """,
            (
                pid, name, provider, url, model, critic_model,
                critic_url, critic_api_key, critic_mode, api_key,
                workdir, mode, web_search, is_default, now_ms,
            ),
        )
        row = conn.execute("SELECT * FROM presets WHERE id = ?", (pid,)).fetchone()

    assert row is not None
    return _public_preset(row)


def delete_preset(preset_id: str) -> bool:
    init_db()
    pid = str(preset_id or "").strip()
    if not pid:
        return False
    with _DB_LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM presets WHERE id = ?", (pid,))
        return cur.rowcount > 0


def get_setting(key: str, default: str = "") -> str:
    """Internal backend helper returning a single raw setting value (or default)."""
    if not _db_path().exists():
        return default
    init_db()
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return str(row["value"] or "")


def set_settings(values: dict[str, Any]) -> dict[str, Any]:
    """Upsert multiple key/value settings. Empty string deletes non-secret or clears secret if clear_empty."""
    init_db()
    now_ms = int(time.time() * 1000)
    with _DB_LOCK, _connect() as conn:
        for raw_key, raw_val in values.items():
            key = str(raw_key or "").strip()
            if not key or len(key) > 80:
                continue
            secret = 1 if _is_secret_key(key) else 0
            if raw_val is None:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
                continue
            val = str(raw_val).strip()
            if secret and not val:
                # Preserve existing secret unless explicitly set to null.
                continue
            conn.execute(
                """
                INSERT INTO settings (key, value, is_secret, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    is_secret = excluded.is_secret,
                    updated_at = excluded.updated_at
                """,
                (key, val, secret, now_ms),
            )
    return list_settings()


def list_settings() -> dict[str, Any]:
    """Return all stored settings with secrets masked (safe for frontend API)."""
    init_db()
    with _DB_LOCK, _connect() as conn:
        rows = conn.execute("SELECT key, value, is_secret, updated_at FROM settings ORDER BY key").fetchall()
    out: dict[str, Any] = {}
    for r in rows:
        key = str(r["key"])
        val = str(r["value"] or "")
        if r["is_secret"] or _is_secret_key(key):
            out[key] = {"is_secret": True, "has_value": bool(val), "masked": mask_secret(val)}
        else:
            out[key] = {"is_secret": False, "value": val}
    return out


# ---------------------------------------------------------------------------
# Per-chat / per-project workspaces
# ---------------------------------------------------------------------------


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _sanitize_ws_id(raw_id: str | None) -> str:
    if raw_id is None or not str(raw_id).strip():
        return f"ws-{uuid.uuid4().hex[:12]}"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(raw_id).strip()).strip(".-")[:80]
    if not cleaned or not _SAFE_WS_ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Invalid workspace_id.")
    return cleaned


def _sanitize_filename(raw_name: str) -> str:
    base = Path(str(raw_name or "").replace("\\", "/")).name.strip()
    base = _SAFE_FILENAME_RE.sub("_", base).strip(" .")
    if not base or base.startswith(".") or ".." in base:
        raise ValueError(f"Invalid filename: {raw_name!r}")
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        allowed = ", ".join(sorted(ALLOWED_UPLOAD_EXTS))
        raise ValueError(f"Unsupported file type '{ext}' for '{base}'. Allowed: {allowed}")
    return base


def _list_dir_files(data_dir: Path) -> list[dict[str, Any]]:
    if not data_dir.exists() or not data_dir.is_dir():
        return []
    files: list[dict[str, Any]] = []
    for p in sorted(data_dir.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_file() or p.suffix.lower() not in ALLOWED_UPLOAD_EXTS:
            continue
        if not _is_within(p, data_dir):
            continue
        files.append({"name": p.name, "rel_path": p.name, "kind": "file", "size": p.stat().st_size, "ext": p.suffix.lower(), "deletable": True})
    return files


def _list_dir_entries(
    data_dir: Path,
    *,
    max_depth: int = 3,
    deletable: bool = False,
) -> list[dict[str, Any]]:
    """List project entries (subfolders + supported data files) for linked workspaces."""
    if not data_dir.exists() or not data_dir.is_dir():
        return []
    entries: list[dict[str, Any]] = []

    def _walk(current: Path, depth: int) -> None:
        if len(entries) >= MAX_LISTED_ENTRIES:
            return
        try:
            children = sorted(current.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for p in children:
            if len(entries) >= MAX_LISTED_ENTRIES:
                return
            if not _is_within(p, data_dir):
                continue
            rel = p.relative_to(data_dir).as_posix()
            if p.is_dir():
                if p.name.lower() in _SKIP_LIST_DIRS:
                    continue
                entries.append(
                    {"name": rel, "rel_path": rel, "kind": "directory", "size": 0, "ext": "", "deletable": False}
                )
                if depth < max_depth:
                    _walk(p, depth + 1)
            elif p.is_file() and p.suffix.lower() in ALLOWED_UPLOAD_EXTS:
                entries.append(
                    {
                        "name": rel,
                        "rel_path": rel,
                        "kind": "file",
                        "size": p.stat().st_size,
                        "ext": p.suffix.lower(),
                        "deletable": deletable,
                    }
                )

    _walk(data_dir, 0)
    return entries


def validate_local_folder(raw_path: str) -> Path:
    """Validate a user-selected local directory (read-only link; blocks sensitive system dirs)."""
    p = Path(str(raw_path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_dir():
        raise ValueError(f"Directory does not exist: {raw_path}")
    lower_parts = {part.lower() for part in p.parts}
    if lower_parts & _BLOCKED_LINK_PARTS:
        raise ValueError("Selected directory is in a restricted system or credential path.")
    return p


def list_folder_entries(folder_path: Path, *, max_depth: int = 3) -> list[dict[str, Any]]:
    """List project folders and supported data files (CSV/JSON/TXT/MD) recursively."""
    return _list_dir_entries(folder_path, max_depth=max_depth, deletable=False)


def list_folder_files(folder_path: Path) -> list[dict[str, Any]]:
    """Backward-compatible alias used by the folder picker."""
    return list_folder_entries(folder_path)


def _public_workspace(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    data_path = Path(d["data_dir"]) if d.get("data_dir") else Path()
    if not d.get("data_dir"):
        entries: list[dict[str, Any]] = []
    elif d["kind"] == "managed":
        entries = _list_dir_files(data_path)
    else:
        entries = _list_dir_entries(data_path, max_depth=3, deletable=False)
    file_count = sum(1 for e in entries if e.get("kind") == "file")
    return {
        "id": d["id"],
        "name": d["name"],
        "kind": d["kind"],
        "local_path": d["data_dir"] if d["kind"] == "linked" else "",
        "mission": d["mission"],
        "preset_id": d["preset_id"],
        "files": entries,
        "file_count": file_count,
        "entry_count": len(entries),
        "created_at": int(d["created_at"]),
        "updated_at": int(d["updated_at"]),
    }


def list_workspaces() -> list[dict[str, Any]]:
    init_db()
    with _DB_LOCK, _connect() as conn:
        rows = conn.execute("SELECT * FROM workspaces ORDER BY updated_at DESC").fetchall()
    return [_public_workspace(r) for r in rows]


def get_workspace_raw(ws_id: str) -> dict[str, Any] | None:
    init_db()
    wid = str(ws_id or "").strip()
    if not wid or not _SAFE_WS_ID_RE.match(wid):
        return None
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (wid,)).fetchone()
    return dict(row) if row else None


def get_workspace(ws_id: str) -> dict[str, Any] | None:
    raw = get_workspace_raw(ws_id)
    return _public_workspace(raw) if raw else None


def create_or_update_workspace(payload: dict[str, Any]) -> dict[str, Any]:
    """Create or update a workspace for a chat/project.

    - kind='managed' (default): creates an isolated folder runs/workspaces/<id>/data/ for uploads.
    - kind='dataset': links read-only to an existing folder in data/<dataset>.
    """
    init_db()
    raw_id = str(payload.get("id") or "").strip()
    wid = _sanitize_ws_id(raw_id or None)
    now_ms = int(time.time() * 1000)

    dataset = str(payload.get("dataset") or "").strip()
    local_path = str(payload.get("local_path") or "").strip()
    mission = str(payload.get("mission") or "").strip()
    preset_id = str(payload.get("preset_id") or "").strip()
    raw_name = str(payload.get("name") or "").strip()

    with _DB_LOCK, _connect() as conn:
        existing = conn.execute("SELECT * FROM workspaces WHERE id = ?", (wid,)).fetchone()
        lp = validate_local_folder(local_path) if local_path else None

        # Linking the same folder twice should select the existing workspace, not duplicate it.
        if lp is not None and not raw_id:
            duplicate = conn.execute(
                "SELECT * FROM workspaces WHERE kind = 'linked' AND data_dir = ?",
                (str(lp),),
            ).fetchone()
            if duplicate is not None:
                wid = str(duplicate["id"])
                existing = duplicate

        if lp is not None:
            kind = "linked"
            data_dir = str(lp)
            name = raw_name or (existing["name"] if existing else lp.name)
        elif dataset:
            ds_path = (DATA_DIR / Path(dataset).name).resolve()
            if not _is_within(ds_path, DATA_DIR) or not ds_path.is_dir():
                raise ValueError(f"Unknown dataset folder in data/: {dataset}")
            kind = "dataset"
            data_dir = str(ds_path)
            name = raw_name or (existing["name"] if existing else ds_path.name)
        elif existing is not None:
            kind = str(existing["kind"])
            data_dir = str(existing["data_dir"])
            name = raw_name or str(existing["name"])
            if not mission:
                mission = str(existing["mission"] or "")
            if not preset_id:
                preset_id = str(existing["preset_id"] or "")
        else:
            kind = "managed"
            ws_data_dir = (workspaces_root() / wid / "data").resolve()
            if not _is_within(ws_data_dir, workspaces_root()):
                raise ValueError("Invalid workspace path.")
            ws_data_dir.mkdir(parents=True, exist_ok=True)
            data_dir = str(ws_data_dir)
            name = raw_name or wid

        created_at = int(existing["created_at"]) if existing else now_ms
        conn.execute(
            """
            INSERT INTO workspaces (id, name, kind, data_dir, mission, preset_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                kind = excluded.kind,
                data_dir = excluded.data_dir,
                mission = excluded.mission,
                preset_id = excluded.preset_id,
                updated_at = excluded.updated_at
            """,
            (wid, name, kind, data_dir, mission, preset_id, created_at, now_ms),
        )
        row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (wid,)).fetchone()

    assert row is not None
    return _public_workspace(row)


def save_workspace_files(ws_id: str, files: list[dict[str, Any]]) -> dict[str, Any]:
    """Save uploaded data files (CSV/JSON/TXT/MD) into a managed workspace's data/ folder."""
    raw = get_workspace_raw(ws_id)
    if raw is None:
        create_or_update_workspace({"id": ws_id, "name": ws_id})
        raw = get_workspace_raw(ws_id)
    assert raw is not None
    if raw["kind"] != "managed":
        raise ValueError("Cannot upload files into a read-only built-in dataset workspace.")

    ws_data_dir = Path(raw["data_dir"]).resolve()
    if not _is_within(ws_data_dir, workspaces_root()):
        raise ValueError("Invalid workspace storage path.")
    ws_data_dir.mkdir(parents=True, exist_ok=True)

    current_bytes = sum(p.stat().st_size for p in ws_data_dir.iterdir() if p.is_file())
    saved_names: list[str] = []

    for fobj in files:
        if not isinstance(fobj, dict):
            continue
        safe_name = _sanitize_filename(str(fobj.get("name") or ""))
        if "content_base64" in fobj and fobj["content_base64"] is not None:
            data = base64.b64decode(str(fobj["content_base64"]), validate=True)
        elif "content" in fobj and fobj["content"] is not None:
            data = str(fobj["content"]).encode("utf-8")
        else:
            raise ValueError(f"File '{safe_name}' missing 'content' or 'content_base64'.")

        if len(data) > MAX_UPLOAD_FILE_BYTES:
            raise ValueError(f"File '{safe_name}' exceeds {MAX_UPLOAD_FILE_BYTES // (1024 * 1024)} MB limit.")

        target = (ws_data_dir / safe_name).resolve()
        if not _is_within(target, ws_data_dir):
            raise ValueError("Path traversal blocked.")

        old_size = target.stat().st_size if target.exists() else 0
        if current_bytes - old_size + len(data) > MAX_WORKSPACE_BYTES:
            raise ValueError(f"Workspace exceeds {MAX_WORKSPACE_BYTES // (1024 * 1024)} MB storage limit.")

        target.write_bytes(data)
        current_bytes = current_bytes - old_size + len(data)
        saved_names.append(safe_name)

    with _DB_LOCK, _connect() as conn:
        conn.execute(
            "UPDATE workspaces SET updated_at = ? WHERE id = ?",
            (int(time.time() * 1000), raw["id"]),
        )
        row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (raw["id"],)).fetchone()

    assert row is not None
    ws_pub = _public_workspace(row)
    ws_pub["saved"] = saved_names
    return ws_pub


def delete_workspace_file(ws_id: str, filename: str) -> bool:
    raw = get_workspace_raw(ws_id)
    if raw is None or raw["kind"] != "managed":
        return False
    ws_data_dir = Path(raw["data_dir"]).resolve()
    if not _is_within(ws_data_dir, workspaces_root()):
        return False
    safe_name = _sanitize_filename(filename)
    target = (ws_data_dir / safe_name).resolve()
    if not _is_within(target, ws_data_dir) or not target.is_file():
        return False
    target.unlink()
    with _DB_LOCK, _connect() as conn:
        conn.execute(
            "UPDATE workspaces SET updated_at = ? WHERE id = ?",
            (int(time.time() * 1000), raw["id"]),
        )
    return True


def delete_workspace(ws_id: str) -> bool:
    raw = get_workspace_raw(ws_id)
    if raw is None:
        return False
    with _DB_LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM workspaces WHERE id = ?", (raw["id"],))
        deleted = cur.rowcount > 0
    if deleted and raw["kind"] == "managed":
        ws_dir = (workspaces_root() / raw["id"]).resolve()
        if _is_within(ws_dir, workspaces_root()) and ws_dir.exists():
            shutil.rmtree(ws_dir, ignore_errors=True)
    return deleted


# ---------------------------------------------------------------------------
# Lightweight local auth (scrypt salted hashes + SQLite sessions)
# ---------------------------------------------------------------------------


def _hash_password(password: str, salt_hex: str) -> str:
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt_hex),
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return dk.hex()


def has_any_users() -> bool:
    init_db()
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
    return row is not None


def register_user(username: str, password: str) -> dict[str, Any]:
    init_db()
    uname = str(username or "").strip()
    pw = str(password or "")
    if len(uname) < 2 or len(uname) > 64:
        raise ValueError("Username must be 2-64 characters.")
    if len(pw) < 6:
        raise ValueError("Password must be at least 6 characters.")
    uid = str(uuid.uuid4())
    salt = secrets.token_hex(16)
    pw_hash = _hash_password(pw, salt)
    now_ms = int(time.time() * 1000)
    try:
        with _DB_LOCK, _connect() as conn:
            conn.execute(
                "INSERT INTO users (id, username, pw_salt, pw_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (uid, uname, salt, pw_hash, now_ms),
            )
    except sqlite3.IntegrityError as exc:
        raise ValueError("Username already exists.") from exc
    return {"id": uid, "username": uname}


def login_user(username: str, password: str) -> dict[str, Any]:
    init_db()
    uname = str(username or "").strip()
    pw = str(password or "")
    with _DB_LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
        if row is None:
            raise ValueError("Invalid username or password.")
        candidate = _hash_password(pw, str(row["pw_salt"]))
        if not hmac.compare_digest(candidate, str(row["pw_hash"])):
            raise ValueError("Invalid username or password.")
        token = secrets.token_urlsafe(32)
        now_ms = int(time.time() * 1000)
        expires = now_ms + AUTH_SESSION_TTL_MS
        conn.execute(
            "INSERT INTO auth_sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, row["id"], now_ms, expires),
        )
    return {"token": token, "user": {"id": row["id"], "username": row["username"]}, "expires_at": expires}


def get_session_user(token: str) -> dict[str, Any] | None:
    tok = str(token or "").strip()
    if not tok:
        return None
    init_db()
    now_ms = int(time.time() * 1000)
    with _DB_LOCK, _connect() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, s.expires_at
            FROM auth_sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (tok,),
        ).fetchone()
        if row is None:
            return None
        if int(row["expires_at"]) < now_ms:
            conn.execute("DELETE FROM auth_sessions WHERE token = ?", (tok,))
            return None
    return {"id": row["id"], "username": row["username"]}


def logout_session(token: str) -> None:
    tok = str(token or "").strip()
    if not tok:
        return
    init_db()
    with _DB_LOCK, _connect() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token = ?", (tok,))

"""Model access – owner: Nicolas.

OpenAI-compatible client: works with local servers (llama.cpp, Ollama, LM Studio)
and cloud APIs (OpenRouter, DeepSeek, Z.AI, OpenCode, OpenAI, or any custom base URL).
Every call is logged to runs/<run_id>/usage.jsonl (see PROJECT_PROMPT.md 5.5).
"""
from __future__ import annotations

from contextlib import contextmanager
import contextvars
import json
import logging
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, AuthenticationError, BadRequestError, InternalServerError, OpenAI, RateLimitError

try:
    import store as _store
except ImportError:
    _store = None  # type: ignore[assignment]

logger = logging.getLogger("beeyondminds.llm")

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = REPO_ROOT / "runs"

# Load .env once without overriding already exported environment variables.
load_dotenv(REPO_ROOT / ".env", override=False)

# Thread- and request-safe per-call config overrides (replaces mutating global os.environ).
_CONFIG_OVERRIDES: contextvars.ContextVar[dict[str, str]] = contextvars.ContextVar(
    "beeyondminds_llm_overrides", default={}
)

_RETRYABLE_ERRORS = (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError)
_MAX_TRANSIENT_RETRIES = 3


@contextmanager
def config_override(overrides: dict[str, str]) -> Iterator[None]:
    """Temporarily override LLM config keys strictly for the current execution context."""
    merged = {**_CONFIG_OVERRIDES.get(), **{k: v for k, v in overrides.items() if v is not None}}
    token = _CONFIG_OVERRIDES.set(merged)
    try:
        yield
    finally:
        _CONFIG_OVERRIDES.reset(token)


def _cfg_get(key: str) -> str:
    """Read config value: context override -> process env (.env) -> SQLite store."""
    ctx_val = _CONFIG_OVERRIDES.get().get(key)
    if ctx_val is not None and ctx_val.strip():
        return ctx_val.strip()
    val = os.getenv(key)
    if val is not None and val.strip():
        return val.strip()
    if _store is not None:
        return _store.get_setting(key, "").strip()
    return ""

PROVIDER_BASE_URLS: dict[str, str] = {
    "local": "http://localhost:8080/v1",
    "llamacpp": "http://localhost:8080/v1",
    "llama.cpp": "http://localhost:8080/v1",
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "claude": "https://api.anthropic.com/v1",
    "openai": "https://api.openai.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "deepseek": "https://api.deepseek.com/v1",
    "zai": "https://api.z.ai/api/paas/v4",
    "z.ai": "https://api.z.ai/api/paas/v4",
    "zhipu": "https://api.z.ai/api/paas/v4",
    "groq": "https://api.groq.com/openai/v1",
    "mistral": "https://api.mistral.ai/v1",
    "together": "https://api.together.xyz/v1",
    "xai": "https://api.x.ai/v1",
    "perplexity": "https://api.perplexity.ai",
    "fireworks": "https://api.fireworks.ai/inference/v1",
    "moonshot": "https://api.moonshot.cn/v1",
    "opencode": "https://opencode.ai/zen/v1",
}

# Abstract role names allowed in mission YAML `models:` blocks.
MODEL_ROLE_ALIASES = {"cheap", "default", "strong", "strong_other_family"}

_CLIENT_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()
_CLIENTS: dict[tuple[str, str, float], OpenAI] = {}
_NO_JSON_MODE: set[tuple[str, str]] = set()

_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", flags=re.DOTALL | re.IGNORECASE)


def is_local_endpoint(base_url: str) -> bool:
    """Return True when base_url points to a local server (llama.cpp, Ollama, etc.)."""
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local")


def _step_env_prefix(step: str) -> str:
    base = re.split(r"[^a-zA-Z0-9]+", step.strip().lower())[0]
    if base in {"explore", "solve", "critic"}:
        return f"LLM_{base.upper()}"
    return "LLM"


def resolve_config(step: str, model: str | None = None) -> dict[str, Any]:
    """Resolve provider base_url, api_key, model and timeout for a pipeline step.

    Priority:
      - Step-specific env vars (e.g. LLM_CRITIC_BASE_URL / _PROVIDER / _API_KEY / _MODEL)
      - Global env vars (LLM_BASE_URL / LLM_PROVIDER / LLM_API_KEY / LLM_MODEL)
      - Explicit `model` arg overrides env unless it is an abstract mission alias
        ("cheap", "default", "strong_other_family").
    """
    prefix = _step_env_prefix(step)

    provider = (
        _cfg_get(f"{prefix}_PROVIDER")
        or _cfg_get("LLM_PROVIDER")
        or ""
    ).strip().lower()

    base_url = (
        _cfg_get(f"{prefix}_BASE_URL")
        or _cfg_get("LLM_BASE_URL")
        or PROVIDER_BASE_URLS.get(provider, "")
        or PROVIDER_BASE_URLS["openrouter"]
    ).strip()

    local = is_local_endpoint(base_url)

    api_key = (
        _cfg_get(f"{prefix}_API_KEY")
        or _cfg_get("LLM_API_KEY")
        or ("local" if local else "")
    ).strip()

    placeholder_keys = {
        "sk-or-v1-your-key",
        "your-api-key",
        "sk-...",
        "sk-your-key",
        "replace-me",
        "changeme",
    }
    if api_key and api_key.lower() in placeholder_keys:
        raise RuntimeError(
            f"LLM_API_KEY is still a placeholder ({api_key[:12]}…). "
            "Put a real key in .env (or /api/settings) and unset any exported LLM_API_KEY shell variable."
        )

    # Resolve model name: handle abstract role aliases from mission YAMLs cleanly.
    resolved_model: str
    if model and model.strip().lower() not in MODEL_ROLE_ALIASES:
        resolved_model = model.strip()
    else:
        alias = (model or "").strip().lower()
        alias_env = {
            "cheap": _cfg_get("LLM_MODEL_CHEAP"),
            "strong": _cfg_get("LLM_MODEL_STRONG"),
            "strong_other_family": _cfg_get("LLM_MODEL_STRONG") or _cfg_get("LLM_CRITIC_MODEL"),
        }.get(alias)
        resolved_model = (
            _cfg_get(f"{prefix}_MODEL")
            or alias_env
            or _cfg_get("LLM_MODEL")
            or ("local-model" if local else "deepseek/deepseek-chat")
        ).strip()

    default_timeout = 180.0 if local else 90.0
    timeout = float(_cfg_get("LLM_TIMEOUT") or str(default_timeout))
    temperature = float(_cfg_get("LLM_TEMPERATURE") or "0.1")
    default_max_tokens = 1500 if local else 3000
    max_tokens = int(
        _cfg_get(f"{prefix}_MAX_TOKENS")
        or _cfg_get("LLM_MAX_TOKENS")
        or str(default_max_tokens)
    )

    if not api_key and not local:
        raise RuntimeError(
            f"Missing API key for step '{step}' ({base_url}). "
            f"Set LLM_API_KEY (or {prefix}_API_KEY) in .env, or point LLM_BASE_URL to a local server."
        )

    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": resolved_model,
        "local": local,
        "timeout": timeout,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }


def _get_client(base_url: str, api_key: str, timeout: float) -> OpenAI:
    key = (base_url, api_key, timeout)
    with _CLIENT_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)
            _CLIENTS[key] = client
        return client


def _extract_usage(resp: Any, *, local: bool) -> tuple[int, int, float]:
    usage = getattr(resp, "usage", None)
    if usage is None:
        return 0, 0, 0.0

    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)

    if local:
        return prompt_tokens, completion_tokens, 0.0

    cost = getattr(usage, "cost", None)
    if cost is None:
        extra = getattr(usage, "model_extra", None) or {}
        cost = extra.get("cost")
    if cost is None and hasattr(usage, "model_dump"):
        try:
            cost = usage.model_dump().get("cost")
        except Exception:
            cost = None

    try:
        cost_usd = float(cost) if cost is not None else 0.0
    except (TypeError, ValueError):
        cost_usd = 0.0

    return prompt_tokens, completion_tokens, round(cost_usd, 8)


def _estimate_cost(prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate cost from configurable per-1M-token prices (for providers that omit cost)."""
    try:
        input_price = float(_cfg_get("LLM_INPUT_PRICE_PER_M") or 0)
        output_price = float(_cfg_get("LLM_OUTPUT_PRICE_PER_M") or 0)
    except (TypeError, ValueError):
        return 0.0
    if input_price <= 0 and output_price <= 0:
        return 0.0
    return round(
        (prompt_tokens / 1_000_000) * input_price
        + (completion_tokens / 1_000_000) * output_price,
        8,
    )


def _log_usage(
    *,
    run_id: str,
    step: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    latency_ms: int,
    status: str,
    cost_estimated: bool = False,
) -> None:
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_id,
        "member": os.getenv("TEAM_MEMBER", "unknown"),
        "step": step,
        "model": model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": cost_usd,
        "cost_estimated": cost_estimated,
        "latency_ms": latency_ms,
        "status": status,
    }
    line = json.dumps(record, ensure_ascii=False) + "\n"

    run_log = RUNS_DIR / run_id / "usage.jsonl"
    global_log = RUNS_DIR / "usage.jsonl"

    with _LOG_LOCK:
        run_log.parent.mkdir(parents=True, exist_ok=True)
        with run_log.open("a", encoding="utf-8") as fh:
            fh.write(line)
        with global_log.open("a", encoding="utf-8") as fh:
            fh.write(line)


def parse_json_response(raw: str) -> dict[str, Any]:
    """Parse a JSON object from an LLM reply (tolerating <think> tags and code fences)."""
    if not raw or not raw.strip():
        raise ValueError("Empty LLM response")

    cleaned = _THINK_RE.sub("", raw).strip()

    # Try direct parse first.
    candidates: list[str] = [cleaned]

    # Try fenced blocks if present.
    for match in _FENCE_RE.finditer(cleaned):
        candidates.append(match.group(1).strip())

    # Try outermost JSON object slice.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])

    last_err: Exception | None = None
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
            last_err = ValueError(f"Expected JSON object, got {type(parsed).__name__}")
        except json.JSONDecodeError as exc:
            last_err = exc

    snippet = cleaned[:200].replace("\n", " ")
    raise ValueError(f"Invalid JSON from model ({last_err}): {snippet!r}")


def _call_once(
    client: OpenAI,
    *,
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    local: bool,
) -> tuple[str, int, int, float, int]:
    """Send a single completion request, with automatic fallback if json_object is unsupported."""
    is_openrouter = "openrouter.ai" in base_url.lower()
    use_json_mode = (base_url, model) not in _NO_JSON_MODE

    def _build_kwargs(json_mode: bool) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if is_openrouter:
            kwargs["extra_body"] = {"usage": {"include": True}}
        return kwargs

    def _create_with_retry(json_mode: bool) -> Any:
        for attempt in range(_MAX_TRANSIENT_RETRIES):
            try:
                return client.chat.completions.create(**_build_kwargs(json_mode))
            except _RETRYABLE_ERRORS as exc:
                if attempt + 1 >= _MAX_TRANSIENT_RETRIES:
                    raise
                delay = (0.8 * (2**attempt)) + random.uniform(0.0, 0.35)
                logger.warning("Transient LLM error (%s), retrying in %.2fs", type(exc).__name__, delay)
                time.sleep(delay)
        raise RuntimeError("Unreachable retry loop exit")

    t0 = time.perf_counter()
    try:
        resp = _create_with_retry(use_json_mode)
    except BadRequestError:
        if not use_json_mode:
            raise
        # Provider/model rejected response_format=json_object -> remember & retry without it.
        _NO_JSON_MODE.add((base_url, model))
        t0 = time.perf_counter()
        resp = _create_with_retry(False)

    latency_ms = int((time.perf_counter() - t0) * 1000)
    content = ""
    if resp.choices:
        content = resp.choices[0].message.content or ""
    prompt_tokens, completion_tokens, cost_usd = _extract_usage(resp, local=local)
    return content, prompt_tokens, completion_tokens, cost_usd, latency_ms


def chat(
    system: str,
    user: str,
    *,
    step: str,
    run_id: str,
    model: str | None = None,
) -> dict[str, Any]:
    """Send one system + user message, return the parsed JSON answer.

    - JSON mode where available; on invalid JSON retry once with "Return valid JSON only."
    - Log ts, run_id, member, step, model, prompt_tokens, completion_tokens, cost_usd, latency_ms, status.
    - Never print or log the API key.
    """
    cfg = resolve_config(step, model=model)
    client = _get_client(cfg["base_url"], cfg["api_key"], cfg["timeout"])

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    last_error: Exception | None = None
    for attempt in range(2):
        step_label = step if attempt == 0 else f"{step}_retry"
        # On a JSON retry, give the model more room: explore/solve outputs can be long.
        attempt_max_tokens = cfg["max_tokens"] if attempt == 0 else min(max(cfg["max_tokens"], 3000) * 2, 8000)
        try:
            raw, p_tok, c_tok, cost, latency_ms = _call_once(
                client,
                base_url=cfg["base_url"],
                model=cfg["model"],
                messages=messages,
                temperature=cfg["temperature"],
                max_tokens=attempt_max_tokens,
                local=cfg["local"],
            )
        except Exception as exc:
            _log_usage(
                run_id=run_id,
                step=step_label,
                model=cfg["model"],
                prompt_tokens=0,
                completion_tokens=0,
                cost_usd=0.0,
                latency_ms=0,
                status=f"error:{type(exc).__name__}",
            )
            if isinstance(exc, AuthenticationError):
                raise RuntimeError(
                    f"Authentication failed for {cfg['base_url']} (model: {cfg['model']}). "
                    "Check LLM_API_KEY / LLM_PROVIDER; no request was accepted. "
                    "If the key was exported in your shell, it overrides .env."
                ) from exc
            raise

        try:
            parsed = parse_json_response(raw)
            estimated = False
            if cost == 0 and not cfg["local"] and (p_tok or c_tok):
                estimated_cost = _estimate_cost(p_tok, c_tok)
                if estimated_cost > 0:
                    cost = estimated_cost
                    estimated = True
            _log_usage(
                run_id=run_id,
                step=step_label,
                model=cfg["model"],
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=cost,
                latency_ms=latency_ms,
                status="ok",
                cost_estimated=estimated,
            )
            return parsed
        except ValueError as exc:
            last_error = exc
            estimated = False
            if cost == 0 and not cfg["local"] and (p_tok or c_tok):
                estimated_cost = _estimate_cost(p_tok, c_tok)
                if estimated_cost > 0:
                    cost = estimated_cost
                    estimated = True
            _log_usage(
                run_id=run_id,
                step=step_label,
                model=cfg["model"],
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=cost,
                latency_ms=latency_ms,
                status="invalid_json",
                cost_estimated=estimated,
            )
            if attempt == 0:
                messages = [
                    *messages,
                    {"role": "assistant", "content": raw[:2000]},
                    {
                        "role": "user",
                        "content": (
                            "Your previous answer was not valid JSON (it may have been truncated). "
                            "Return ONLY a single valid JSON object. Keep lists short (max 10 items) "
                            "and close all brackets."
                        ),
                    },
                ]

    raise ValueError(f"Failed to get valid JSON for step '{step}' after retry: {last_error}")

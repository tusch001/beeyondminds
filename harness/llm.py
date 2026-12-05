"""Model access – owner: Nicolas.

OpenAI-compatible client: works with OpenRouter (cloud) and llama.cpp / Ollama (local) via LLM_BASE_URL.
Every call is logged to runs/<run_id>/usage.jsonl (see PROJECT_PROMPT.md 5.5).
"""


def chat(system: str, user: str, *, step: str, run_id: str, model: str | None = None) -> dict:
    """Send one system + user message, return the parsed JSON answer.

    - JSON mode where available; on invalid JSON retry once with "Return valid JSON only."
    - Log ts, run_id, member, step, model, prompt_tokens, completion_tokens, cost_usd, latency_ms, status.
    - Never print or log the API key.
    """
    raise NotImplementedError

# Agent instructions (read automatically by OpenCode, Codex, Cursor & co.)

1. Read `PROJECT_PROMPT.md` completely before doing anything. It defines structure, interfaces and rules.
2. Check `TODO.md` for the current task of the person you are helping.
3. Only edit files owned by that person (see PROJECT_PROMPT.md section 2). Do not change interfaces (section 5 + 6) without being told to.
4. No topic-specific code, file names or column names in `harness/`. Everything topic-specific goes into `missions/*.yaml`.
5. Every LLM call goes through `harness/llm.py` `chat()`; token usage must be logged.
6. Never print, log or commit API keys. `.env` stays local.
7. Keep it simple: Python 3.11, only `openai`, `python-dotenv`, `pyyaml`, `pandas`.
8. Commit only your own files with messages like `backend: ...` / `frontend: ...`.

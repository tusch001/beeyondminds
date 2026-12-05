# Installation & Setup – beeyondminds

This guide is for a fresh machine (team member, jury laptop, Linux/WSL, Windows).
The harness itself has **no build step** and only four Python packages.

---

## 1. Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.11+** | 3.11 recommended (tested with 3.11.1). 3.12/3.14 also work, but 3.11 is the project target. |
| Git | For cloning and updates. |
| Internet | For cloud models and for the Bootstrap CDN used by the UI. |
| Optional: Docker | Only for the local SearXNG web search. Without it, Wikipedia fallback is used. |
| Optional: API key | DeepSeek, OpenRouter, OpenAI, Gemini, Anthropic or a local model server. |

> **No key is needed to start the server/UI.** The server starts with no `.env`; configure a preset
> in the UI afterwards. Only CLI runs (`harness/run.py`) need a key in `.env`.

---

## 2. Install (Windows PowerShell)

```powershell
git clone https://github.com/tusch001/beeyondminds
cd beeyondminds

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt

Copy-Item .env.example .env
notepad .env
```

Then run the self-check:

```powershell
python harness\doctor.py
```

Start the UI:

```powershell
python harness\server.py
```

Open **http://127.0.0.1:8765/**.

### Install (Linux / macOS / WSL)

```bash
git clone https://github.com/tusch001/beeyondminds
cd beeyondminds

python3.11 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
nano .env

python harness/doctor.py
python harness/server.py
```

---

## 3. Configure without editing `.env` (recommended for the UI)

1. Start `python harness/server.py` (works without a key).
2. Open http://127.0.0.1:8765/.
3. Right sidebar → **Presets → Neu**.
4. Enter URL, model and API key, e.g. DeepSeek:

| Field | Value |
|---|---|
| URL | `https://api.deepseek.com/v1` |
| Model | `deepseek-flash` |
| API Key | your DeepSeek key |
| Mode | Extern |
| Critic model (optional) | `deepseek-flash` / another provider |

5. Save, select the preset, then chat.

The key is stored in the browser's IndexedDB for the UI. **For CLI runs** it must be in `.env`
(or the SQLite settings store), because the CLI has no browser UI.

### `.env` example (CLI)

```dotenv
LLM_PROVIDER=deepseek
LLM_API_KEY=sk-...
LLM_MODEL=deepseek-flash
LLM_CRITIC_MODEL=deepseek-flash

# Estimated cost for providers without a cost field (USD per 1M tokens):
LLM_INPUT_PRICE_PER_M=0.15
LLM_OUTPUT_PRICE_PER_M=0.60

TEAM_MEMBER=your-name
```

---

## 4. Optional: local SearXNG web search

```bash
docker compose -f docker-compose.search.yml up -d
```

- UI: Settings → Websuche → provider **SearXNG**, URL `http://localhost:8889`.
- Without Docker/key, search falls back to Wikipedia (quality: limited).
- If port 8889 is busy, change it in `docker-compose.search.yml`.

---

## 5. First smoke test

```powershell
# CLI (needs a valid .env key)
python harness\run.py --mission missions\demo_expense_audit.yaml --limit 1

# or UI
python harness\server.py
# open http://127.0.0.1:8765/
```

`harness/doctor.py` checks Python, packages, files, `.env`, model config and whether a local server
is already running.

---

## 6. Common problems

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: No module named 'dotenv'` | Activate `.venv` and `pip install -r requirements.txt`. |
| `401 – User not found` / `AuthenticationError` | Invalid/placeholder key, or an exported shell `LLM_API_KEY` overrides `.env`. Run `unset LLM_API_KEY LLM_BASE_URL LLM_PROVIDER LLM_MODEL` (Linux) or `Remove-Item Env:LLM_API_KEY` (PowerShell), fix `.env`, re-run `doctor.py`. |
| Base URL is OpenRouter but key is DeepSeek | Set `LLM_PROVIDER=deepseek` and remove `LLM_BASE_URL`, or set it to `https://api.deepseek.com/v1`. |
| Server starts but models are empty | Normal without a key. Create a preset in the UI or set `.env`. |
| `python` is the wrong version | Use `py -3.11` / `python3.11`, or create the venv explicitly. |
| Port 8765 busy | The server tries 8766, 8767, …; check the terminal output. |
| UI looks unstyled | Bootstrap is loaded from a CDN; offline? Use internet or vendor the assets. |
| `.env` accidentally copied from `.env.example` | Replace placeholder `sk-or-v1-your-key` with a real key; `doctor.py` flags placeholders. |
| VS Code MCP not visible | Open the **beeyondminds** folder and check `docs/VS_CODE.md`. |

---

## 7. Tested versions

At hand-over the project was tested with:

```text
Python 3.11.1
openai 3.65.0
pandas 3.1.2
python-dotenv 1.2.4
PyYAML 6.0.4
```

`requirements.txt` is intentionally minimal and unpinned for portability; if a future package
release breaks, pin these tested versions.

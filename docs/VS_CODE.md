# VS Code Setup – Models, MCP & Harness

This guide covers the two **separate** VS Code integrations:

1. **Model provider** – add DeepSeek / OpenRouter / local models as a *Custom Endpoint* so they appear in the VS Code Chat model picker.
2. **beeyondminds harness (MCP)** – let the VS Code agent call `run_mission`, `ask_data`, `verify_run`, etc., which actually runs the governed harness pipeline.

> The Custom Endpoint only gives VS Code a model. The harness checks/rules/critic only run when the agent calls the MCP tools.

---

## A. Add a model as Custom Endpoint (screenshot flow)

In VS Code:

1. Open the Chat view.
2. Click the model picker → **Manage Models…**  
   (or Command Palette → **Chat: Manage Language Models**).
3. Select **Add Models** → **Custom Endpoint**.
4. Enter a group name, e.g. `beeyondminds DeepSeek`.

> **If VS Code asks for an “API Type”:** choose **Chat Completions / OpenAI-compatible**.  
> Do **not** choose *Responses API* (OpenAI `/v1/responses`), *Anthropic Messages* or native *Gemini* — DeepSeek,
> OpenRouter, Ollama, llama.cpp and LM Studio all speak the OpenAI **Chat Completions** shape:
> `POST {base_url}/chat/completions` with `Authorization: Bearer <key>`.

5. Fill in the endpoint/model fields. Values for common providers:

### DeepSeek (recommended for this repo)

| Field | Value |
|---|---|
| API type | OpenAI-compatible / Chat Completions |
| Base URL | `https://api.deepseek.com/v1` |
| API key | your `sk-...` DeepSeek key |
| Model ID | `deepseek-flash` (or `deepseek-chat`, `deepseek-reasoner`) |
| Display name | `DeepSeek Flash` |
| Context size | `1000000` (DeepSeek Flash; use `128000` for legacy chat) |
| Max output | `8192` (safe default) |
| Capabilities | text/chat; tool calling if offered |
| Pricing (optional) | input `0.15`, output `0.60` per 1M tokens (off-peak) |

### OpenRouter (one key, many models)

| Field | Value |
|---|---|
| Base URL | `https://openrouter.ai/api/v1` |
| API key | `sk-or-v1-...` |
| Model ID | e.g. `google/gemini-2.5-flash-lite`, `deepseek/deepseek-chat`, `anthropic/claude-sonnet-5` |
| Context / pricing | see OpenRouter model page; optional metadata |

### Local (Ollama / llama.cpp / LM Studio)

| Engine | Base URL | API key | Model ID |
|---|---|---|---|
| Ollama | `http://localhost:11434/v1` | `ollama` | `qwen2.5:7b` |
| llama.cpp | `http://localhost:8080/v1` | `local` | loaded model ID |
| LM Studio | `http://localhost:1234/v1` | `local` | loaded model ID |

6. Save. The model appears in the Chat model picker.
7. Repeat **Add Models** for more models/groups (e.g. one group for DeepSeek, one for local).

### Correct `chatLanguageModels.json` example (DeepSeek)

VS Code opens this file after the wizard. The empty `id`, `name` and `url` fields must be filled; `url` is the **full Chat Completions route**, not just the base URL:

```json
[
  {
    "name": "beeyondminds DeepSeek",
    "vendor": "customendpoint",
    "apiKey": "${input:chat.lm.secret.6e6cf657}",
    "apiType": "chat-completions",
    "models": [
      {
        "id": "deepseek-flash",
        "name": "DeepSeek Flash",
        "url": "https://api.deepseek.com/v1/chat/completions",
        "toolCalling": true,
        "vision": false,
        "maxInputTokens": 128000,
        "maxOutputTokens": 16000
      }
    ]
  }
]
```

Notes:
- `id` = exact provider model ID (`deepseek-flash`, `deepseek-chat`, `deepseek-reasoner`).
- `url` must include `/v1/chat/completions`; a bare base URL may fail or be resolved wrongly.
- `maxInputTokens + maxOutputTokens` must not exceed the model context window. `128000 + 16000` is a safe conservative setup; for the full 1M window use e.g. `917504 + 131072` after checking the model.
- `toolCalling: true` is required for agent mode; set `vision: true` only if you actually need image input.
- Keep the `${input:...}` secret reference; never paste a raw key into the JSON.
- Restart VS Code if the model does not show up immediately.

For OpenRouter, use `https://openrouter.ai/api/v1/chat/completions`; for Ollama `http://localhost:11434/v1/chat/completions`; for llama.cpp `http://localhost:8080/v1/chat/completions`.

> UI labels vary slightly by VS Code version. If a field is optional (context size, pricing, capabilities), you can leave it empty; the model still works for basic chat.
>
> Do **not** put `http://127.0.0.1:8765` here. Port 8765 is the harness API, not an OpenAI chat endpoint.

---

## B. Add the beeyondminds MCP server

The repo already ships `.vscode/mcp.json`:

```json
{
  "servers": {
    "beeyondminds-harness": {
      "type": "stdio",
      "command": "${workspaceFolder}/.venv/Scripts/python.exe",
      "args": ["${workspaceFolder}/harness/mcp_server.py"]
    }
  }
}
```

### Automatic (VS Code 1.102+)

1. Open the **beeyondminds repo folder** in VS Code (not another project folder such as `WebDevFrontend`).
   `.vscode/mcp.json` is workspace-local; if you open a different folder, the server is not loaded.
2. Reload the window once (`Developer: Reload Window`).
3. Open Chat → **Configure Tools** (tools icon) → enable **beeyondminds-harness**.

If you want to use it from another workspace, run **MCP: Add Server** there and point it at the
absolute path of this repo (`<repo>/.venv/Scripts/python.exe`, `<repo>/harness/mcp_server.py`).

> **Browser presets ↔ MCP presets:** the web UI stores presets through the backend API
> (`/api/presets`, persisted in the local SQLite store `runs/config.db`). It only falls back to the
> browser's IndexedDB when an older server without that endpoint is running. MCP and CLI read the
> same SQLite store, so `list_presets` and the web UI normally show the same presets; use
> `apply_preset_template` or `POST /api/presets` to seed presets on a fresh setup.

### Manual via UI

1. Command Palette → **MCP: Add Server**.
2. Choose **STDIO**.
3. Command: `${workspaceFolder}/.venv/Scripts/python.exe`
4. Arguments: `${workspaceFolder}/harness/mcp_server.py`
5. Save as workspace server.

On macOS/Linux use `${workspaceFolder}/.venv/bin/python`.

### Available MCP tools

| Tool | Purpose |
|---|---|
| `list_presets` | stored presets (keys masked) |
| `list_preset_templates` | 1-click provider templates |
| `apply_preset_template` | create a preset from a template |
| `list_missions` | missions + datasets |
| `list_models` | models from a preset/provider |
| `run_mission` | run a mission with optional `preset` |
| `ask_data` | ad-hoc question on a folder / chat |
| `list_runs` / `get_run` | inspect results |
| `verify_run` | re-verify an existing answer with the critic |

Example prompts in Copilot Agent Mode:

- *“List my presets.”*
- *“Run demo_expense_audit with preset `DeepSeek`, limit 3.”*
- *“Ask the Blätter workspace: which projects are inside?”*
- *“Verify run 20261205-174052-qa_adhoc_qa item Q1.”*

---

## C. Start the harness server & UI

### Option 1 – VS Code task

1. `Ctrl+Shift+P` → **Tasks: Run Task**.
2. Choose **Harness: Server starten**.
3. Open `http://127.0.0.1:8765/` in **Simple Browser**  
   (`Ctrl+Shift+P` → **Simple Browser: Show**).

### Option 2 – terminal

```powershell
.\.venv\Scripts\python.exe harness\server.py
```

The server auto-increments the port if 8765 is busy; check the terminal output.

---

## D. Model endpoint vs. harness – which one to use?

| Goal | Use |
|---|---|
| Chat with DeepSeek/Claude/local in VS Code | **Custom Endpoint** (Part A) |
| Run rules/checks/compute/critic on a dataset | **MCP `run_mission`** (Part B) |
| Ask about a workspace with citations | **MCP `ask_data`** |
| Re-check an existing answer | **MCP `verify_run`** or UI button |
| Use the full web UI | **harness server** (Part C) |

The VS Code model picker selects the model for the *agent*; the harness preset is selected inside the MCP tool call and applies endpoint/key/model/critic server-side.

---

## E. Troubleshooting

| Symptom | Fix |
|---|---|
| Custom endpoint model not listed | Re-open **Manage Language Models**, check Base URL ends with `/v1`, API key valid, model ID exact |
| 401/403 | Wrong key or provider blocks the model; test with `curl`/`python` against the same base URL |
| 404 model | Model ID invalid (e.g. `deepseek-flash`, not `deepseek-flash-2026`) |
| MCP tools missing | Reload window; check **Output → MCP**; run `python harness/mcp_server.py` manually. Ensure VS Code is opened on **this** repo, or add the server globally with absolute paths |
| Tool not used in chat | Use **Agent Mode**, enable the tools, and ask explicitly: *“Call beeyondminds-harness `list_missions`.”* A normal chat answer is not a harness run |
| `list_presets` empty | The web UI persists presets through `/api/presets` in the same SQLite store; if it still shows none, seed one via `apply_preset_template` or check that the server is running against the expected repo |
| MCP Python error | `.vscode/mcp.json` must point to the project `.venv` Python; install `requirements.txt` |
| Port busy | Harness server picks the next port; check terminal, or stop the old `python harness/server.py` |
| UI shows old JS | Harness serves static files with `Cache-Control: no-store`; hard-refresh once (`Ctrl+F5`) |

---

## F. Security

- API keys for Custom Endpoints are stored by VS Code, not in this repo.
- Harness keys live in `.env` and/or the local `runs/config.db` (gitignored, masked in API responses).
- Never commit `.env`, `runs/config.db` or keys.

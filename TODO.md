# TODO – Team overview

Status: `[ ]` open · `[~]` in progress · `[x]` done. Everyone updates **their own section** only.
Milestone = what must work before the next phase starts.

---

## Phase 0 – Setup (everyone, ~15 min)
- [x] Repo, branches `main` / `backend` / `frontend`, PROJECT_PROMPT.md, prompts, missions, mock results – Nicolas
- [x] Clone, checkout own branch, `pip install -r requirements.txt`, `.env` from `.env.example` – everyone
- [x] Read PROJECT_PROMPT.md (backend) / frontend/README.md (frontend) – everyone

---

## Nicolas – Backend lead (`harness/llm.py`, `harness/run.py`, `harness/server.py`, `harness/search.py`, `harness/rules.md`, `harness/prompts/`)
**Phase 1–3 – core, checks, handover & server bridge**
- [x] `llm.chat()`: Multi-provider OpenAI client (`llama.cpp`, OpenRouter, DeepSeek, Z.AI/GLM, OpenCode, OpenAI), step overrides (`LLM_CRITIC_*`), `<think>`/fence JSON parsing, 1 retry, `max_tokens`
- [x] usage logging → `runs/<run_id>/usage.jsonl` + `runs/usage.jsonl`
- [x] `run.py`: mission YAML, `tasks_file`, EXPLORE → SOLVE (+ compute/search loop, max 3 rounds) → CRITIC (+ 1-round factual crosscheck) → 3-layer prompt-injection defense + PII/leak/ID post-guardrails → `results.json` + `runs/index.json` + `proposals.json`
- [x] fail-safe per item, `--limit`, `--resume`, `--question`, `--data-dir`, `--web-search`, small-model context cap
- [x] `search.py`: corporate-secure opt-in web search (Brave / Tavily / SearXNG / Wikipedia zero-config fallback) + outbound DLP PII filter
- [x] `server.py` + `frontend/js/app.js`: hardened local server (`frontend/`-only root, endpoint/path allowlists, `/api/health`, `/api/runs`, `/api/runs/<id>`, `/api/run`, `/api/chat`) + live chat connection
- [x] `frontend` + `backend` zusammengeführt und nach `main` gepusht (`632731c`) – Backend + Frontend-UI + Results-Viewer auf einem Stand
- [x] `git push origin backend` + `backend` → `main` gemerged/gepusht (Abgabe)

**Phase 5 – backend store & final demo runs**
- [x] `sqlite3`-Store (`runs/config.db`, keine neue Dependency) für Model-Presets, Keys & Workspaces + `/api/presets`, `/api/settings`, `/api/workspaces` (Keys nur maskiert zum Frontend)
- [x] Multi-Workspace-Verwaltung (mehrere verknüpfte/hochgeladene Workspaces, aktiver Workspace, Projektordner-Liste) + Chat-Session-Handling (keine doppelten „Neue Sitzung“, Chats persistent)
- [x] Kosten-Transparenz für Provider ohne `cost`-Feld (Token-Preise → `cost_usd`, `cost_estimated`; UI zeigt „geschätzt“) + „Antwort erneut prüfen“ (`/api/verify`, `verifications.json`)
- [x] Multi-Provider-Websuche (Brave/Tavily/SearXNG/Wikipedia) + Auswahl im Settings-Modal + lokale SearXNG-Instanz (`docker-compose.search.yml`, Port 8889)
- [x] Echte Demo-Runs + Backups in `runs/examples/`: `demo_expense_audit`, `uc1_sales_kpis`, `uc2_service_reports`, Web-Search-Q&A
- [x] README/PITCH auf finalen Stand gebracht (Provider, Search, VS Code, Status)
- [x] Backup-Branch `backup/submission-2026-12-05` angelegt und gepusht
- [x] `main` + `backend` auf `450563f` synchronisiert und gepusht
- [ ] Run 2 mit `wiki/decisions.jsonl` als Knowledge-Reuse-Demo (escalated → verified)
- [ ] 1× lokaler Smoke-Test mit `llama-server` (z. B. 4B-Modell, `LLM_PROVIDER=local`)
- [ ] OpenRouter-Shared-Key ist aufgebraucht; für Team-Runs DeepSeek/local nutzen oder Key erneuern

---

## Patricia – Backend (`harness/data_tools.py`, `missions/`, `wiki/`)
**Phase 1–5 – data, checks, compute, missions, wiki**
- [x] `load()`, `profile()`, `run_checks()` (inkl. Near-Duplicates, PII, Prompt Injections, Orphan IDs, Mixed Dates, Spelling Variants)
- [x] `items()`, `context()` (inkl. automatischem Foreign-Key-Lookup), `compute()` (gehärtete AST-Sandbox + `_SAFE_PD` + `num()` + ISO-festes `dt()`)
- [x] Beispiel-Missions UC1–UC3 + ungesehenes Mini-Dataset `demo_expense_audit`
- [x] `wiki/` (`README.md`, `definitions.md`, `decisions.jsonl` Demo-Entscheidung) + `load_knowledge()`, `save_proposals()`
- [x] `PITCH.md` erstellt

**Offen bis Pitch**
- [x] `PITCH.md` kurz mit dem finalen Stand abgeglichen (Websuche + DLP + 3-Schichten-Injection-Schutz + Live-UI auf `http://127.0.0.1:8765/`)
- [x] Optional: `demo_expense_audit.yaml` Trap-Hinweise aus `rules`/`open_questions` straffen, falls die Demo-Falle komplett überraschend wirken soll

---

## Fabi – Frontend lead (`frontend/`)
- [x] Chat-UI mit Sessions, Folder Explorer, Preset/Settings-Modal, Markdown-Formatter, Theme (`frontend/`)
- [x] `frontend` → `main` gemerged + Live-Anbindung an `/api/chat` funktioniert
- [x] **Must-have Results-Viewer** (API: `GET /api/runs` & `GET /api/runs/<run_id>`):
  - [x] Run-Auswahl + Summary (`verified` / `uncertain` / `escalated`, `traps_found`, Tokens, Kosten)
  - [x] Item-Liste + Detail (Antwort, Konfidenz, Methode, Quellen, Pro/Contra, offene Punkte)
- [x] Info-Hinweis im Settings-Modal bei lokalem Preset: „Lokale Modelle können leistungs-/intelligenzseitig begrenzt sein“ (nur Hinweis, kein Hardblock)
- [x] Presets auf `GET/POST/DELETE /api/presets` umgestellt – Keys werden maskiert ausgeliefert; IndexedDB nur noch Fallback
- [x] Login-Screen an `/api/auth/*` angebunden (Register/Login/Logout, optional via `HARNESS_REQUIRE_AUTH=1`)
- [x] `frontend/README.md` auf aktuellen Stand bringen (Chat, Workspaces, Results-Viewer, harness/server.py)

## Julia – Frontend (`frontend/`) – tasks assigned by Fabi
- [x] **Traps-View** (gruppiert nach `type` mit `where` & `handling` aus `GET /api/runs/<run_id>`)
- [x] **Decisions-View** (`open_questions` & `conflicts` mit Empfehlung)
- [x] Generischer Renderer für `details`

---

## Milestones
| # | Milestone | Status | Owner |
|---|---|---|---|
| M1 | EXPLORE runs on any data folder | [x] | Nicolas + Patricia |
| M2 | first real `results.json` (live run `$0.003`) | [x] | Nicolas |
| M3 | unseen topic (`demo_expense_audit`) runs without core change | [x] | Patricia |
| M4 | frontend + backend merged on `main` & live chat connected | [x] | Nicolas + Fabi |
| M5 | Results-Viewer + Backup-Runs in `runs/examples/` + Pitch-Probe | [~] | everyone |

**Submission:** `main` + `backend` = `450563f`; Backup-Branch `backup/submission-2026-12-05`.

## Demo / pitch (last hour, everyone)
- [ ] 3-min story: problem → harness (rules, mission, knowledge, checks, handover) → live run → traps found → same core, other topic (`demo_expense_audit`)
- [ ] show cost per run (`usage.jsonl`), 3-layer prompt-injection defense & local-model switch (1 line in `.env`)
- [x] Backup-Runs in `runs/examples/` bereit halten
- [ ] Demo 2× trocken durchspielen

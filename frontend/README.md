# Frontend – Agent Workspace & Results Viewer

**Owner:** Fabi (lead) + Julia · **Stack:** HTML + CSS + Vanilla JavaScript (ES modules) + Bootstrap 5 (CDN)

This document describes the frontend that is actually implemented. It replaces the original planning brief, which is kept at the bottom as an archive.

---

## 1. Purpose

The frontend is the human handover layer of the harness. It combines:

- a **chat workspace** for running the harness ad hoc (sessions, workspaces, presets),
- a **read-only results viewer** for inspecting finished runs (summary, items, critic, traps, decisions),
- **settings** for the optional web search and a hint about local models,
- an **optional account** for the local auth mode.

The frontend never recomputes business logic. Every answer, status, trap and decision comes from the backend; the UI only renders and explains it. The interface is topic-agnostic: no dataset, column or mission name is hard-coded.

---

## 2. Screens

### 2.1 Chat (default view)

- **Session history (left sidebar):** list of chats, click to switch, `+ Neu` to start a new one, trash icon to delete. The app always starts with one fresh, empty **“Neue Sitzung”**; the old “Willkommen & Demo” session no longer exists.
- **Workspaces / Arbeitsordner (left sidebar):** lists managed and linked workspaces plus their files. `Öffnen` adds a folder via the native directory picker (linked workspace) or the browser upload fallback. Files can be removed individually.
- **Chat history (`<ul id="chat-list">`):** every message is an `<li>` containing flexible blocks (markdown, status badge, attachments, code block).
- **Composer:** auto-growing textarea, send button, file-type dropdown (image / document / code-text, extensible via `FILE_TYPES`), attachment chips, and a small line above the input that shows the **active preset** (name, Lokal/Extern badge, URL).
- **Markdown output:** headings, bold/italic/strikethrough, inline code, lists, quotes, tables, fenced code blocks with language label and copy button.
- **Sources as anchors:** source strings of the form `web#https://…` are rendered as clickable links (`target="_blank"`, `rel="noopener noreferrer"`). Non-URL sources stay as chips/code.
- **Export:** downloads the active chat as a Markdown file (`# title`, messages, status, code, attachments).
- **View switch:** `Chat` ⇄ `Ergebnisse` in the top bar.

### 2.2 Ergebnisse (results viewer)

- **Run picker:** dropdown from `GET /api/runs`, refresh button, metadata (mission, timestamp, workspace).
- **Summary cards:** items, verified, uncertain, escalated, traps, tokens, cost (USD).
- **Items tab:** sorted escalated → uncertain → verified; status filter chips with counts. Each item expands to:
  - answer, task id, confidence, method,
  - sources (URLs as anchor tags),
  - pro / contra / open points,
  - **critic verdict** (status, model, pro/contra, rule violations, open points, alternative answer),
  - **generic `details` renderer** (objects, arrays, nested values, empty values),
  - **“Antwort erneut prüfen”** button (`POST /api/verify`) that shows the second reviewer’s verdict.
- **Traps tab:** traps grouped by `type` with localised labels/icons (`duplicate`, `contradiction`, `outdated_version`, `missing_value`, `mixed_dates`, `spelling_variant`, `orphan_id`, `pii`, `prompt_injection`, `conflict`, fallback for unknown types). Shows `where`, `description` and `handling`.
- **Entscheidungen tab:** `open_questions` with recommendations and `conflicts` with sources.
- Topic fields are never assumed; `details` is rendered generically.

### 2.3 Presets (right sidebar)

- Collapsible via the vertical edge arrow; lists all presets with mode badge (Lokal/Extern), API-key indicator, URL and workdir.
- **Preset modal** has three sections:
  1. **Allgemein** – name.
  2. **Verbindung** – environment (Lokal/Extern), URL with provider dropdown (local only shows local providers, external only external ones), API key with show/hide.
  3. **Modelle** – solve/explore model with “load models from endpoint” button and datalist, optional critic model, collapsible “Critic eigenes Ziel” (separate critic URL, key, environment).
- Presets are stored in the backend SQLite store (`/api/presets`); API keys are only returned masked. If an older server without `/api/presets` is used, the UI falls back to IndexedDB (`beeyondminds_ui_db`).
- Create, edit, select and delete are supported.

### 2.4 Settings (gear, top right)

- Web search provider (auto / Brave / Tavily / SearXNG / Wikipedia), keys for Brave and Tavily, SearXNG URL, status line.
- Hint that local models can be limited in capability.
- Loaded/saved via `GET/POST /api/settings`.

### 2.5 Account (optional)

- Top bar account button; login/register modal.
- Only enforced when the backend runs with `HARNESS_REQUIRE_AUTH=1`; otherwise the UI works anonymously and presets fall back to IndexedDB when the API answers `401`.

---

## 3. Navigation & shortcuts

| Action | Control |
|---|---|
| Switch chat ↔ results | Tabs `Chat` / `Ergebnisse` in the top bar |
| New session | `+ Neu` in the session sidebar |
| Switch session | Click an entry in the session list |
| Delete session | Trash icon on the session entry |
| Collapse / expand left sidebar | Vertical arrow at the sidebar edge |
| Collapse / expand right sidebar | Vertical arrow at the sidebar edge |
| Open a folder | `Öffnen` under “Arbeitsordner” |
| Add attachment | `Datei hinzufügen` → file type → picker |
| Send message | `Enter` |
| New line | `Shift + Enter` |
| Export chat | Download icon in the top bar |
| Settings | Gear icon in the top bar |

---

## 4. Data & persistence

| Data | Storage | Notes |
|---|---|---|
| Chat sessions & messages | `localStorage` key `beeyondminds_sessions_v1` | Persisted on every state change; legacy `session-welcome` entries are filtered out; one empty “Neue Sitzung” is reused instead of stacking duplicates. |
| Presets | Backend SQLite via `/api/presets` | Keys masked in responses; IndexedDB fallback only if the endpoint is unavailable. |
| Preset fallback | IndexedDB `beeyondminds_ui_db` → `perks` | Used for older servers / offline static mode. |
| Workspaces & files | Backend (`runs/workspaces/…`) | Managed uploads vs. linked local folders (linked folders are never deleted). |
| Attachments in chat | Sent inline as `files: [{name, content | content_base64}]` to `/api/chat` | Nothing is uploaded before sending. |
| Active preset / workspace | In-memory state, synced from backend | UI re-renders via a small subscribe/notify store. |

---

## 5. Backend API used by the UI

| Endpoint | Used for |
|---|---|
| `GET /api/health` | Connection check, provider/data overview |
| `POST /api/chat` | Send a message (with workspace, preset and inline files) |
| `GET /api/runs`, `GET /api/runs/<run_id>` | Results viewer |
| `POST /api/verify` | Re-check one answer from the item detail |
| `GET/POST /api/workspaces`, `GET/DELETE /api/workspaces/<id>`, `POST /api/workspaces/<id>/files`, `DELETE /api/workspaces/<id>/files/<name>` | Workspace panel, folder uploads, file removal |
| `GET/POST /api/presets`, `DELETE /api/presets/<id>` | Preset list and CRUD |
| `POST /api/models` | “Load models” button in the preset modal |
| `POST /api/pick-folder` | Native folder dialog (linked workspace) |
| `GET/POST /api/settings` | Settings modal (web search) |
| `GET /api/auth/me`, `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/logout` | Optional account modal |

---

## 6. Module map

| File | Responsibility |
|---|---|
| `frontend/index.html` | App shell (top bar, sidebars, chat, results view, settings/auth/preset modals) |
| `frontend/css/styles.css` | Design tokens, glassmorphism theme, layout, components, responsive rules |
| `frontend/js/app.js` | Controller: events, view switching, chat sending, workspaces, settings, auth wiring |
| `frontend/js/state.js` | Central state (sessions, perks, workspaces, attachments), `subscribe/notify`, persistence |
| `frontend/js/renderers.js` | Sessions, folder tree, chat messages, attachments, preset cards, active-preset info |
| `frontend/js/markdown.js` | Safe LLM markdown → DOM (headings, lists, tables, code, source links) |
| `frontend/js/db.js` | IndexedDB preset fallback (`getAllPerks`, `savePerk`, `deletePerk`) |
| `frontend/js/presets.js` | Backend preset client (`/api/presets`) |
| `frontend/js/workspaces.js` | Workspace client + file serialisation (text vs. base64) |
| `frontend/js/results.js` | Runs API client |
| `frontend/js/results-view.js` | Results renderers: summary, items, critic, generic details, traps, decisions |
| `frontend/js/results-controller.js` | Results view controller: run picker, tabs, refresh |
| `frontend/js/auth.js` | Optional auth client (`/api/auth/*`) |

Conventions:

- UI rendering, state and API access are separate modules; no framework, no build step.
- User/content strings are escaped before insertion; URLs are only linked when they are `http(s)` and contain no quotes/angle brackets.
- `results-view.js` treats unknown status/trap types with fallbacks instead of assuming topic fields.

---

## 7. Design system

- Central CSS variables in `:root`: background, sidebar, surface, hover/active, border, text, muted text, accent, danger, layout widths.
- Midnight-violet glassmorphism: translucent panels with `backdrop-filter`, soft glow, high-contrast text (`#ffffff` on `#07060f`).
- Status colours: verified (green), uncertain (amber), escalated (red), traps/accents (violet).
- The left/right sidebars collapse to the edge with an animated arrow; the layout is responsive (left sidebar becomes an overlay below 992 px).
- No separate light theme; the UI is dark only.

---

## 8. Running the frontend

```bash
# recommended: backend + UI + API on one origin
python harness/server.py
# open http://127.0.0.1:8765/
```

The server serves `frontend/` with `Cache-Control: no-store`; after pulling changes a hard refresh (`Ctrl + F5`) is enough.

Static-only fallback (`python -m http.server 8000` → `http://localhost:8000/frontend/`) still renders the shell, but chat, presets (server store), workspaces, settings and the results viewer need the harness API and will show error states.

---

## 9. Browser requirements

- ES modules, `fetch`, `localStorage`, `IndexedDB`, CSS `backdrop-filter`.
- File System Access API (`showDirectoryPicker`) where available; otherwise `<input type="file" webkitdirectory>` fallback for folder selection.
- Clipboard API is optional (copy buttons degrade silently).

---

## 10. Known limitations

- Chat answers are complete run results; there is no token-by-token streaming (a pending indicator is shown while a run is in progress).
- Chat export is Markdown only (no PDF).
- Preset/template management, usage view and run comparison are backend/MCP features; the web UI shows presets and results but not the full settings surface of `harness/store.py`.
- The results viewer is read-only apart from “Antwort erneut prüfen”.
- Auth is optional and intended for local use only.

---

## 11. Demo flow (~1 min)

1. Load the app → a fresh “Neue Sitzung” is open.
2. Pick a preset (right sidebar) and ask a question → markdown answer with status badge.
3. Switch to **Ergebnisse** → summary, open an escalated item → pro/contra, critic, sources.
4. Open **Traps** → “detected, not hidden”; open **Entscheidungen**.
5. Switch to a run of another topic → same UI, no code change.

---

## Archive – original brief

The initial brief asked for a read-only viewer for `runs/index.json` and `runs/<run_id>/results.json` with four must-haves (run picker + summary, item list, traps, decisions), built with plain HTML/JS and no own server.

All four views exist today inside the larger chat workspace described above. The original suggested split (Fabi: layout, run picker, summary, item list; Julia: traps, decisions, generic `details` renderer) was implemented and then extended with chat, workspaces, presets, settings, auth, export and source links.

Git rules remain unchanged: work on `frontend`, only touch `frontend/`, `git pull --rebase` before pushing, Fabi merges into `main`, data-contract changes only after Fabi and Nicolas agree.

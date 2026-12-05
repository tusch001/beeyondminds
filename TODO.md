# TODO – Team overview

Status: `[ ]` open · `[~]` in progress · `[x]` done. Everyone updates **their own section** only.
Milestone = what must work before the next phase starts.

---

## Phase 0 – Setup (everyone, ~15 min)
- [x] Repo, branches `main` / `backend` / `frontend`, PROJECT_PROMPT.md, prompts, missions, mock results – Nicolas
- [ ] Clone, checkout own branch, `pip install -r requirements.txt`, `.env` from `.env.example` – everyone
- [ ] Read PROJECT_PROMPT.md (backend) / frontend/README.md (frontend) – everyone

---

## Nicolas – Backend lead (`harness/llm.py`, `harness/run.py`, `harness/rules.md`, `harness/prompts/`)
**Phase 1 – first LLM call**
- [ ] `llm.chat()`: OpenAI client from `.env`, JSON mode, parse JSON, 1 retry on invalid JSON
- [ ] usage logging → `runs/<run_id>/usage.jsonl` (tokens, cost, latency, member, step)
- [ ] test: one call against OpenRouter **and** one against local llama.cpp
- [ ] `run.py`: load mission YAML, create `run_id` + run folder, resolve tasks (inline or `tasks_file`)
- [ ] prompt filling: `rules.md` + mission rules + knowledge → system; step template + `{{placeholders}}` → user
- [ ] EXPLORE step → `explore.json` (use stubs/dummy data until Patricia's `profile`/`run_checks` work)

**Phase 2 – solve**
- [ ] SOLVE per item → `solve.json`
- [ ] compute loop: if answer has `compute` → `data_tools.compute()` → call again (max 3 rounds) → `computations.json`

**Phase 3 – check + handover**
- [ ] CRITIC per item → `critic.json` (configurable other model)
- [ ] merge in Python → `results.json` (exact format PROJECT_PROMPT.md 6) + update `runs/index.json`
- [ ] merge `backend` → `main`, tell frontend

**Phase 4/5 – harden**
- [ ] run with a local model, shorten prompts where it fails
- [ ] full runs UC1 + UC2, copy best runs to `runs/examples/` for the demo

---

## Patricia – Backend (`harness/data_tools.py`, `missions/`, `wiki/`)
**Phase 1 – data**
- [ ] `load()`: all CSV/JSON/TXT/MD of a folder (UTF-8, everything as string first)
- [ ] `profile()`: columns, row count, 3 samples, id/date column candidates per file
- [ ] `run_checks()` – generic, no topic knowledge:
  - [ ] duplicates (full row + id column)
  - [ ] missing values per column
  - [ ] mixed date formats
  - [ ] spelling variants (same value with different case/spaces in low-cardinality columns)
  - [ ] orphan ids (column with same name in two files, values missing in the master)
  - [ ] PII regex (e-mail, phone, IBAN) in text columns
  - [ ] prompt injection patterns ("ignore previous instructions", "system:", "note to AI", …)
- [ ] test on all 3 example folders → traps make sense?

**Phase 2 – items + compute**
- [ ] `items()`: records of a task from mission `items` config, else `[task]`
- [ ] `context()`: small tables full, big tables as profile, text files
- [ ] `compute()`: run pandas code with `t` dict, return `result` / `error`, no imports, timeout

**Phase 3 – missions**
- [ ] check example missions UC2 + UC3 run **without core change**
- [ ] create one extra mini dataset + mission (unseen topic) to prove agnosticism

**Phase 4 – knowledge**
- [ ] `wiki/definitions.md`, `wiki/decisions.jsonl` format
- [ ] `load_knowledge()`, `save_proposals()`

---

## Fabi – Frontend lead (`frontend/`) – Fabi plans and maintains this section
- [ ] decide tech + split with Julia
- [ ] run picker + summary (from `runs/examples/`)
- [ ] item list + detail (pro / contra / sources / open points)
- [ ] switch to real `runs/` once backend Phase 3 is merged

## Julia – Frontend (`frontend/`) – tasks assigned by Fabi
- [ ] traps view
- [ ] decisions view (open questions, conflicts)
- [ ] generic renderer for `details`

---

## Milestones
| # | Milestone | Owner |
|---|---|---|
| M1 | EXPLORE runs on any data folder | Nicolas + Patricia |
| M2 | first real `results.json` for UC1 | Nicolas |
| M3 | UC2 runs without core change | Patricia |
| M4 | frontend shows real runs | Fabi |
| M5 | demo works twice, incl. unseen topic | everyone |

## Demo / pitch (last hour, everyone)
- [ ] 3-min story: problem → harness (rules, mission, knowledge, checks, handover) → live run → traps found → same core, other topic
- [ ] show cost per run (`usage.jsonl`) and local-model switch (one line in `.env`)

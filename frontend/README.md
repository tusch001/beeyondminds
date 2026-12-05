# Frontend – Brief (Fabi = lead, Julia)

Fabi decides tech, design and split. This is only a starting point.
Read `PROJECT_PROMPT.md` section 6 for the data contract.

## Goal
A read-only viewer for harness results. A human must see at a glance **what the agent did, why, which traps it found and what is still open**. Works for ANY topic – no topic-specific fields.

## Tech (suggestion)
- Static page: plain HTML + JS, or Vite + React if faster for you.
- No own server, no database, no login.
- Reads only: `runs/index.json` and `runs/<run_id>/results.json`.
- Run locally from the repo root: `python -m http.server 8000` → open http://localhost:8000/frontend/
- Until the backend delivers real runs, use the mocks:
  - `runs/examples/index.example.json`
  - `runs/examples/results.example.json`

## Must-have
| # | View | Content |
|---|---|---|
| 1 | **Run picker + summary** | dropdown from `index.json`; counts verified / uncertain / escalated, traps found, tokens, cost |
| 2 | **Item list** | sorted escalated → uncertain → verified, colour per status, filter by status; expand → answer, confidence, method, sources, **pro / contra**, open points, `details` |
| 3 | **Traps** | grouped by `type` (duplicate, prompt_injection, pii, …) with `where` and `handling` |
| 4 | **Decisions for a human** | `open_questions` and `conflicts` with recommendation |

**Rule:** `details` differs per topic → render it generically (key/value, lists, nested objects). Never hard-code topic fields.

## Nice-to-have (only if time)
- Usage view: tokens / cost per step from `runs/<run_id>/usage.jsonl`.
- Compare two runs (e.g. local vs. cloud model).
- Export as Markdown / PDF (handover document).
- Approve knowledge proposals → download as JSON, Patricia moves them into `wiki/`.

## Suggested split (Fabi decides)
- **Fabi:** layout, run picker, summary, item list + detail.
- **Julia:** traps view, decisions view, generic `details` renderer, later usage view.

## Demo flow (~1 min)
1. Pick a run → summary.
2. Open an escalated item → pro / contra / open points.
3. Traps view → "detected, not hidden".
4. Switch to a run of another topic → same UI, no change.

## Git
Work on branch `frontend`, only in `frontend/`. `git pull --rebase` before every push. Fabi merges into `main`.
Changes to the data contract only after Fabi and Nicolas agree.

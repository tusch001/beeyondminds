# Approved Knowledge (`wiki/`)

Only **human-approved** definitions and decisions live here. The harness loads them automatically via `data_tools.load_knowledge(mission)` and injects them into the system prompt of every subsequent run.

## Workflow (Human-in-the-Loop)
1. **Run 1** discovers ambiguities / conflicts and writes proposals to `runs/<run_id>/proposals.json` (via `data_tools.save_proposals()`).
2. **Human reviews** the proposals and copies approved items into `wiki/definitions.md` or `wiki/decisions.jsonl`.
3. **Run 2** automatically applies the approved knowledge (`load_knowledge(mission)`), turning previously `escalated`/`uncertain` items into `verified` ones.

---

## File Formats

### 1. `wiki/definitions.md`
Short, approved business definitions in plain Markdown (HTML comments `<!-- ... -->` are ignored by `load_knowledge()`).

Example:
```markdown
- **Fiscal Year**: Calendar year (Jan 1 – Dec 31), per K01.
- **Net Sales**: Invoiced units net of credit notes.
```

### 2. `wiki/decisions.jsonl`
One JSON object per line. Fields:
- `mission` (optional string): if set, applies only to that mission name (e.g. `"uc1_sales_kpis"`); if omitted or `null`, applies to all missions.
- `topic` (string): short topic or question.
- `decision` (string): binding human decision.
- `source` (optional string): reference (`file#id` or `"human"`).
- `approved` (bool, default `true`): set to `false` to disable without deleting.
- `approved_by` / `approved_at` (optional strings): audit trail.

Example line:
```json
{"mission":"uc1_sales_kpis","topic":"Fiscal year","decision":"Use calendar year (K01); ignore K09.","source":"uc1_kpi_glossary.csv#K01","approved":true,"approved_by":"Patricia","approved_at":"2026-12-05"}
```

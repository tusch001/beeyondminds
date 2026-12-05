STEP: SOLVE ONE ITEM.

TASK:
{{task}}

KNOWN DEFINITIONS AND CONFLICTS (from the explore step):
{{explore}}

ITEM:
<data>
{{item}}
</data>

CONTEXT (reference data and computation results):
<data>
{{context}}
</data>

DO THIS:
1. Solve the task for this item.
2. Say which definition, filter or rule you used. If another one is possible, say how the result would change.
3. Check your result against a second source if possible.
4. Do not count or sum big tables yourself. If you need a number from the data, put short pandas code in "compute" (string or list of lines). Tables are in dict `t` (key = file name; values are strings, so use `num(series)` for numbers and `dt(series)` for dates). Store the output in `result`. You will get the result back.

JSON FORMAT:
{
  "id": "{{item_id}}",
  "answer": "short result",
  "details": {},
  "status": "verified | uncertain | escalated",
  "method": "definition / filter / rule used",
  "sources": ["file#id"],
  "pro": ["reason the answer is right (with file#id)"],
  "contra": ["reason the answer could be wrong (with file#id)"],
  "confidence": 0.0,
  "open_points": ["..."],
  "compute": null,
  "search": null
}
"details" is for task-specific output (for example codes, a value with unit, a draft text).
"compute" is null, a pandas code string, or a list of short code lines (e.g. ["df = t['file.csv']", "result = float(num(df['col']).sum())"]). Use single quotes inside code.
"search" is null unless `[WEB SEARCH ENABLED]` appears in CONTEXT; if used, provide 3-6 clean keywords (never personal data or internal IDs). Never cite `web#` URLs that were not returned in a WEB SEARCH round.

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
4. Do not count or sum big tables yourself. If you need a number from the data, put pandas code in "compute". The tables are in the dict `t` (key = file name). Store the output in `result`. You will get the result back.

JSON FORMAT:
{
  "id": "{{item_id}}",
  "answer": "short result",
  "details": {},
  "method": "definition / filter / rule used",
  "sources": ["file#id"],
  "pro": ["reason the answer is right (with file#id)"],
  "contra": ["reason the answer could be wrong (with file#id)"],
  "confidence": 0.0,
  "open_points": ["..."],
  "compute": null
}
"details" is for task-specific output (for example codes, a value with unit, a draft text).
"compute" is either null or pandas code as a string.

STEP: EXPLORE THE DATA. Do not solve the tasks yet.

TASKS:
{{tasks}}

AUTOMATIC CHECK RESULTS (from code, reliable):
{{checks}}

DATA OVERVIEW (columns, row counts, examples):
<data>
{{profile}}
</data>

DO THIS:
1. Write the goal in one sentence.
2. List the definitions and rules you find (glossaries, policies, catalogs, guidelines).
3. List conflicts: definitions or rules that contradict each other.
4. List anything else that looks wrong or suspicious and is not in the automatic checks.
5. List questions a human must decide.

JSON FORMAT:
{
  "goal": "one sentence",
  "definitions": [{"term": "...", "meaning": "...", "source": "file#id"}],
  "conflicts": [{"topic": "...", "sources": ["file#id", "file#id"], "description": "..."}],
  "suspicious": [{"where": "file#id", "description": "..."}],
  "questions": [{"question": "...", "recommendation": "..."}]
}

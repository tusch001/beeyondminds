# beeyondminds – Agent Harness

Topic-agnostic operating layer for AI agents (Hackathon case "Agents need a harness").
New topic = data folder + one mission file. No code changes.

| Read first | For |
|---|---|
| [PROJECT_PROMPT.md](PROJECT_PROMPT.md) | everyone – structure, interfaces, rules (also paste into your AI assistant) |
| [TODO.md](TODO.md) | who does what, in which order |
| [frontend/README.md](frontend/README.md) | frontend team |

## Quick start
```bash
git clone https://github.com/tusch001/beeyondminds
cd beeyondminds
pip install -r requirements.txt
cp .env.example .env          # add the API key (sent privately)
python harness/run.py --mission missions/uc1_sales_kpis.yaml --limit 3
```

## Layout
```
harness/    core (same for every topic): rules.md, prompts/, run.py, llm.py, data_tools.py
missions/   one YAML per topic (_template.yaml + examples)
data/       datasets, one folder per topic (examples: uc1_sales_kpis, uc2_service_reports, uc3_customer_emails)
wiki/       approved knowledge, reused across runs
runs/       outputs (gitignored, except runs/examples/)
frontend/   read-only results viewer
```

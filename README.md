# Safe Multi-Agent Travel Planner

A student project: several AI agents work together to plan a trip, with safety checks and evaluation.
Work in progress. Done so far: Phase 0 (setup and a first small graph), Phase 1 (MCP tool servers with mock data), Phase 2 (flight, hotel and weather agents that run in parallel), Phase 3 (a supervisor that runs only the agents a request needs), Phase 4 (a budget and a day-by-day plan), Phase 5 (safety layers against bad requests, fake reviews and broken plans) and Phase 5b (a review search by meaning, measured against a keyword search).

## Run it (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # then add your LLM_API_KEY to .env
.venv\Scripts\python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"
.venv\Scripts\python -m app.mcp_client      # lists the tools
.venv\Scripts\python -m pytest
```

See [PROJECT_GUIDE.md](PROJECT_GUIDE.md) for the full plan and [docs/LEARNING_NOTES.md](docs/LEARNING_NOTES.md) for explanations.

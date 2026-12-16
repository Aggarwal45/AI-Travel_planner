# Safe Multi-Agent Travel Planner

A student project: several AI agents work together to plan a trip, with safety checks and evaluation.
Work in progress. Done so far: Phase 0 (setup and a first small graph), Phase 1 (MCP tool servers with mock data), Phase 2 (flight, hotel and weather agents that run in parallel), Phase 3 (a supervisor that runs only the agents a request needs), Phase 4 (a budget and a day-by-day plan), Phase 5 (safety layers against bad requests, fake reviews and broken plans), Phase 5b (a review search by meaning, measured against a keyword search), Phase 6 (you approve the plan or ask for changes, and trips are saved in Postgres), Phase 7 (a web API and a web page; one whole trip ran with the real LLM and real services, but with mock sightseeing places, because the free map servers were down), the first part of Phase 8 (tracing with Langfuse, tokens and cost per agent, saved answers of the web services; the cost comparison is not measured yet) and Phase 10 (everything in Docker, started with one command).

## Run it (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # then add your LLM_API_KEY to .env
.venv\Scripts\python -m app.cli "Plan 4 days in Dubai, budget 80000 INR"      # with a review
.venv\Scripts\python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"    # without one
.venv\Scripts\python -m app.mcp_client      # lists the tools
.venv\Scripts\python -m pytest

# The web page needs two terminals
.venv\Scripts\python -m app.api                        # http://127.0.0.1:8000/docs
.venv\Scripts\streamlit run ui/streamlit_app.py        # http://127.0.0.1:8501
```

## Run it with Docker

```powershell
copy .env.example .env      # then fill in LLM_API_KEY, POSTGRES_PASSWORD and REVIEWS_PASSWORD
docker compose up --build   # page: http://127.0.0.1:8501   API: http://127.0.0.1:8000/docs
```

This starts the page, the API, five tool servers and Postgres, each in its own container. Stop with Ctrl+C. `docker compose down` removes the containers and keeps the trips. `docker compose down -v` also deletes the trips.

## Postgres without the other containers

Trips are saved only if Postgres runs. Without it, everything else works. Choose a password, use it in both places:

```powershell
docker run -d --name travel-postgres -e POSTGRES_USER=travel -e POSTGRES_PASSWORD=YOUR_PASSWORD -e POSTGRES_DB=travel -p 127.0.0.1:5432:5432 -v travel_pgdata:/var/lib/postgresql pgvector/pgvector:1.0.0-pg18
# In .env: DATABASE_URL=postgresql://travel:YOUR_PASSWORD@127.0.0.1:5432/travel
```

See [PROJECT_GUIDE.md](PROJECT_GUIDE.md) for the full plan and [docs/LEARNING_NOTES.md](docs/LEARNING_NOTES.md) for explanations.

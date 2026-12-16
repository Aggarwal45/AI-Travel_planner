# The image of the API: the graph and all agents. It has no tools inside, it calls them over the network.
# Build it from the project folder: docker compose build api

FROM python:3.13-slim

# PYTHONUNBUFFERED: show log lines at once. DONTWRITEBYTECODE: write no __pycache__ folders.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

# The libraries come before our code. Docker keeps this step if only our code changed,
# so most builds take seconds.
COPY docker/constraints.txt docker/
RUN pip install --no-cache-dir -c docker/constraints.txt \
    langgraph langgraph-checkpoint-postgres "psycopg[binary]" \
    langchain langchain-groq langchain-mcp-adapters mcp pydantic python-dotenv httpx \
    fastapi uvicorn langfuse

# The recording is for the demo with 0 requests (LLM_REPLAY=replay).
COPY app/ app/
COPY recordings/ recordings/

# Not root: whoever breaks into this program can then not change the container.
RUN useradd --no-create-home --uid 10001 planner
USER planner

# The healthy/unhealthy state in "docker ps". Compose waits for it before it starts the page.
HEALTHCHECK --interval=10s --timeout=5s --start-period=40s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
CMD ["python", "-m", "app.api"]

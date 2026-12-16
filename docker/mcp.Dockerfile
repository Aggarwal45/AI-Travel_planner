# One image for all five tool servers. The variable SERVER says which one a container starts.
# Build it from the project folder: docker compose build mcp-flights

FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

COPY docker/constraints.txt docker/
RUN pip install --no-cache-dir -c docker/constraints.txt \
    mcp httpx python-dotenv "psycopg[binary]" fastembed numpy rank-bm25

# The servers need only the settings from app/. They have no agents and no prompts.
COPY app/config.py app/visitor.py app/
COPY mcp_servers/ mcp_servers/

# Download the embedding model now (about 90 MB) and save the review vectors. Then a
# container starts fast, and the first search does not need the internet.
RUN python -c "from mcp_servers import common, retrieval; retrieval.load_index(common.load_mock('reviews.json')['reviews'])"
ENV HF_HUB_OFFLINE=1

# The saved answers of the real services are the only thing these containers write.
RUN useradd --no-create-home --uid 10001 tools && mkdir .tool_cache && chown tools .tool_cache \
    && chmod -R a+rX .models .index  # The downloaded files belong to root.
USER tools

ENV MCP_HTTP=true
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
# "exec" makes Python the main program, so "docker stop" reaches it.
CMD ["sh", "-c", "exec python -m mcp_servers.${SERVER}_server"]

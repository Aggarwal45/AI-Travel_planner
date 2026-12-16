# Reads all settings from the .env file, in this one place.
# Every other file imports its settings from here, so keys are never written
# in the code and there is only one place to look when a setting is wrong.

import os
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from app.visitor import visitor_key

# Build the path from this file's location, so it works from any folder.
PROJECT_ROOT = Path(__file__).parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# LLM
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")


def hide_secrets(text):
    """Replace every key and password from .env, for text that goes to a log or to the user."""
    if visitor_key():
        text = text.replace(visitor_key(), "[hidden]")
    for name, value in os.environ.items():
        values = [value]
        if name == "DATABASE_URL" and value:
            # An error can name the password without the rest of the address.
            values.append(urlsplit(value).password or "")
        elif not name.endswith(("_KEY", "_PASSWORD", "_TOKEN")):
            continue
        for secret in values:
            if len(secret) >= 4:  # Replacing a very short value would destroy normal words.
                text = text.replace(secret, "[hidden]")
    return text


def model_for(agent):
    """Return the model of one agent, e.g. MODEL_HOTEL_AGENT in .env, or LLM_MODEL if not set."""
    return os.getenv(f"MODEL_{agent.upper()}") or LLM_MODEL


# true = reuse saved LLM replies while developing. Measurements always switch it off.
LLM_CACHE = os.getenv("LLM_CACHE", "false").strip().lower() == "true"

# record = save the LLM replies of one trip, replay = reuse them, off = neither.
LLM_REPLAY = os.getenv("LLM_REPLAY", "off").strip().lower()
if LLM_REPLAY not in ("record", "replay", "off"):
    # A typo must not silently mean "off", because that would use real requests.
    raise ValueError("LLM_REPLAY in .env must be record, replay or off.")
# How often to try again when the LLM provider is busy or we hit its rate limit.
LLM_MAX_RETRIES = 2
# How often to ask again when Groq answers json_validate_failed. LLM_MAX_RETRIES does not
# cover this error. Each retry is a real request and is counted in llm_calls.
LLM_JSON_RETRIES = 1

# Used when the user does not say where the trip starts.
DEFAULT_ORIGIN = os.getenv("DEFAULT_ORIGIN", "Delhi")

# Values in .env are always text, so we turn "true" into a real True.
MOCK_MODE = os.getenv("MOCK_MODE", "true").strip().lower() == "true"

# true = only the sightseeing places are sample data, everything else stays real.
# For days when every free map server is down. The plan and the page say so.
MOCK_ATTRACTIONS = os.getenv("MOCK_ATTRACTIONS", "false").strip().lower() == "true"

# true = keep the answers of real web services for a while (mcp_servers/tool_cache.py).
TOOL_CACHE = os.getenv("TOOL_CACHE", "true").strip().lower() == "true"

# Only for the evaluation, e.g. 2026-12-16. Prompts contain today's date, so without this
# the same test case would be a different question every day. Empty = the real date.
FIXED_TODAY = os.getenv("FIXED_TODAY", "")


def today():
    return date.fromisoformat(FIXED_TODAY) if FIXED_TODAY else date.today()


# Only for Docker. Where the tool servers are, e.g. http://mcp-{name}:8000/mcp
# Empty = start them on this computer as separate programs.
MCP_URL = os.getenv("MCP_URL", "")
# true = a tool server waits for requests over HTTP. false = it talks to the program that started it.
MCP_HTTP = os.getenv("MCP_HTTP", "false").strip().lower() == "true"
# 127.0.0.1 = only this computer can reach the API, because it has no login.
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT") or 8000)

# Used in later phases. They can stay empty for now.
NOMINATIM_USER_AGENT = os.getenv("NOMINATIM_USER_AGENT", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
ORS_API_KEY = os.getenv("ORS_API_KEY", "")
# The old address, api.openrouteservice.org, was switched off in November 2026.
ORS_BASE_URL = os.getenv("ORS_BASE_URL", "https://api.heigit.org/openrouteservice")
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_BASE_URL = os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com")
# Traces need both keys. Set TRACING=false in .env to switch them off without removing the keys.
TRACING = (
    os.getenv("TRACING", "true").strip().lower() == "true"
    and bool(LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY)
)
AVIATIONSTACK_API_KEY = os.getenv("AVIATIONSTACK_API_KEY", "")

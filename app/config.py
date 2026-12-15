# Reads all settings from the .env file, in this one place.
# Every other file imports its settings from here, so keys are never written
# in the code and there is only one place to look when a setting is wrong.

import os
from pathlib import Path

from dotenv import load_dotenv

# Build the path from this file's location, so it works from any folder.
PROJECT_ROOT = Path(__file__).parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# LLM
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")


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

# Used when the user does not say where the trip starts.
DEFAULT_ORIGIN = os.getenv("DEFAULT_ORIGIN", "Delhi")

# Values in .env are always text, so we turn "true" into a real True.
MOCK_MODE = os.getenv("MOCK_MODE", "true").strip().lower() == "true"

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
LANGFUSE_HOST = os.getenv("LANGFUSE_HOST", "")
AVIATIONSTACK_API_KEY = os.getenv("AVIATIONSTACK_API_KEY", "")

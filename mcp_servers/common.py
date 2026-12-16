# Small helpers shared by all MCP servers: read mock data, call a web API,
# and find a place on the map. Keeping them here avoids copying the same code
# five times.

import json
import time
from pathlib import Path

import httpx

from app import config
from mcp_servers.tool_cache import ask_once

MOCK_FOLDER = Path(__file__).parent / "mock_data"

# Nominatim and Overpass ask every program to say who is calling.
USER_AGENT = config.NOMINATIM_USER_AGENT or "travel-planner-student-project"


def load_mock(filename):
    """Read one JSON file from mock_data/."""
    return json.loads((MOCK_FOLDER / filename).read_text(encoding="utf-8"))


def find_by_name(data, name):
    """Look up a name in a dictionary, ignoring upper/lower case."""
    for key in data:
        if key.lower() == name.strip().lower():
            return data[key]
    raise ValueError(f"No mock data for '{name}'. Available: {', '.join(data)}")


# Errors that are often gone a moment later. Not 429 (too many requests): asking again at
# once would make it worse. Not 400 or 401: the same question gets the same answer.
TRY_AGAIN = {500, 502, 503, 504}


def fetch_json(method, url, retries=2, timeout=30, **options):
    """Call a web API and return its JSON answer. Free services fail sometimes, so we try again."""
    host = httpx.URL(url).host
    for attempt in range(retries + 1):
        last_attempt = attempt == retries
        try:
            response = httpx.request(method, url, timeout=timeout, **options)
            if response.status_code not in TRY_AGAIN or last_attempt:
                break
        except httpx.RequestError as error:
            if last_attempt:
                raise RuntimeError(f"Could not reach {host}: {type(error).__name__}") from None
        time.sleep(attempt + 1)  # Wait a little longer every time.

    # We write our own error message because the one from httpx contains the full
    # URL, and for some APIs the URL contains our secret key. Tool errors are
    # shown to the LLM, so a key in there would leak.
    if response.is_error:
        raise RuntimeError(f"{host} returned error {response.status_code}")

    # Some servers say "200 OK" but send an HTML error page instead of JSON.
    try:
        return response.json()
    except ValueError:
        raise RuntimeError(f"{host} did not return JSON, it may be down") from None


def geocode_real(place):
    """Find the coordinates of a place with Nominatim (OpenStreetMap)."""
    question = {"q": place, "format": "jsonv2", "limit": 1, "accept-language": "en"}

    def ask():
        time.sleep(1)  # Nominatim allows at most 1 request per second.
        return fetch_json(
            "GET", "https://nominatim.openstreetmap.org/search", params=question, headers={"User-Agent": USER_AGENT}
        )

    results = ask_once("places", question, ask)
    if not results:
        raise ValueError(f"Place not found: {place}")
    return {
        "name": results[0]["display_name"],
        "latitude": float(results[0]["lat"]),
        "longitude": float(results[0]["lon"]),
    }

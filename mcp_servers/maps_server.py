# MCP server that offers three tools: geocode, find_attractions and travel_time.
# Mock mode reads maps.json (and hotels.json, so we can travel from a hotel).
# Real mode uses OpenStreetMap services. Only travel_time needs a key.

import math
import re
import sys
from functools import cache

import httpx
from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import USER_AGENT, fetch_json, find_by_name, geocode_real, load_mock, run_server
from mcp_servers.tool_cache import ask_once, is_complete

mcp = FastMCP("maps", log_level="WARNING")

# Our category names -> the labels OpenStreetMap uses.
CATEGORIES = {
    "sightseeing": ("tourism", "attraction"),
    "museum": ("tourism", "museum"),
    "park": ("leisure", "park"),
    "beach": ("natural", "beach"),
    "shopping": ("shop", "mall"),
}

# Our travel modes -> the names OpenRouteService uses.
MODES = {"driving": "driving-car", "walking": "foot-walking"}

# Used in mock mode to estimate travel time.
SPEED_KMH = {"driving": 30, "walking": 5}

# Free public servers with the same OpenStreetMap data. They are often busy, so we try them in
# this order. They only get the coordinates of the city, nothing about the user.
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",  # the main server
    "https://overpass.kumi.systems/api/interpreter",  # a well-known community mirror
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",  # last choice, run by the company behind Mail.ru
]
MAX_PLACES = 15  # per category


def geocode_mock(place):
    """Search the mock cities, attractions and hotels."""
    places = {}
    for city, details in load_mock("maps.json")["cities"].items():
        places[city] = details
        for attraction in details["attractions"]:
            places[attraction["name"]] = attraction
    for hotel in load_mock("hotels.json")["hotels"]:
        places[hotel["name"]] = hotel

    found = find_by_name(places, place)
    return {"name": place, "latitude": found["latitude"], "longitude": found["longitude"]}


def find_place(place):
    """place is a name, or coordinates as "latitude,longitude"."""
    if re.fullmatch(r"-?[\d.]+,-?[\d.]+", place):
        latitude, longitude = place.split(",")
        return {"name": place, "latitude": float(latitude), "longitude": float(longitude)}
    return geocode_mock(place) if config.MOCK_MODE else geocode_real(place)


def distance_km(a, b):
    """Straight-line distance between two points (the haversine formula).
    The Earth is round, so we cannot just subtract the coordinates."""
    lat1, lat2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    half_lat = (lat2 - lat1) / 2
    half_lon = math.radians(b["longitude"] - a["longitude"]) / 2
    h = math.sin(half_lat) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(half_lon) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))  # 6371 km = radius of the Earth


def ask_overpass(query):
    """Send a query to the first Overpass server that answers."""
    for url in OVERPASS_URLS:
        try:
            # No retries here: the next server is our retry. All three together must stay
            # below the limit for one tool, TOOL_TIMEOUT_SECONDS in app/agents/common.py.
            answer = fetch_json(
                "POST", url, retries=0, timeout=40, data={"data": query}, headers={"User-Agent": USER_AGENT}
            )
            if is_complete(answer):
                return answer
            # Too slow: Overpass then sends only a part of the places, or none.
            raise RuntimeError(f"{httpx.URL(url).host} stopped before the answer was complete")
        except RuntimeError as error:
            # Not print(): MCP uses the normal output.
            print(f"Map server failed: {error}", file=sys.stderr)
    raise RuntimeError("No map server answered")


def fame(place):
    """In how many languages the name is translated. Without this we got a tree and a
    fountain in Paris, but not the Eiffel Tower."""
    return sum(key.startswith("name:") for key in place["tags"])


@cache  # Places do not move: one question per city, also when we plan again.
def places_near(city):
    """Return {category: [attractions]}, the famous ones first."""
    place = geocode_real(city)
    near = f"(around:10000,{place['latitude']},{place['longitude']})"  # 10 km
    # All categories in one question: the free servers are often busy, so we ask only once.
    # Famous places have a Wikidata entry, so asking for it removes unknown ones.
    # Small places are stored as points (node), big ones as outlines (way): nw = both.
    parts = [f'nw["{key}"="{value}"]["name"]["wikidata"]{near};' for key, value in CATEGORIES.values()]
    query = f"[out:json][timeout:35];({''.join(parts)});out center tags;"
    answer = ask_once("places", query, lambda: ask_overpass(query))
    found = sorted(answer["elements"], key=fame, reverse=True)

    places = {}
    for category, (key, value) in CATEGORIES.items():
        by_name = {}  # The same place can be stored twice, as a point and as an outline.
        for item in found:
            if item["tags"].get(key) == value:
                name = item["tags"].get("name:en", item["tags"]["name"])
                point = item.get("center", item)  # A way has its middle point in "center".
                by_name.setdefault(name, {
                    "name": name, "category": category, "latitude": point["lat"], "longitude": point["lon"],
                })
        places[category] = list(by_name.values())[:MAX_PLACES]
    return places


def travel_time_real(start, end, mode):
    """Return (kilometres, minutes) by road from OpenRouteService."""
    if not config.ORS_API_KEY:
        raise ValueError("ORS_API_KEY is missing. Add it to .env or use MOCK_MODE=true.")

    url = f"{config.ORS_BASE_URL}/v2/directions/{MODES[mode]}"
    question = {
        # This API wants longitude first, the opposite of most others.
        "start": f"{start['longitude']},{start['latitude']}",
        "end": f"{end['longitude']},{end['latitude']}",
    }
    data = ask_once("travel_time", [url, question], lambda: fetch_json(
        "GET", url, headers={"Authorization": config.ORS_API_KEY}, params=question
    ))
    summary = data["features"][0]["properties"]["summary"]
    # .get because the API may leave these out when the distance is zero.
    return summary.get("distance", 0) / 1000, summary.get("duration", 0) / 60


@mcp.tool()
def geocode(place: str) -> dict:
    """Find the latitude and longitude of a city, attraction or hotel."""
    return find_place(place)


@mcp.tool()
def find_attractions(city: str, category: str) -> dict:
    """Find attractions in a city.
    category is one of: sightseeing, museum, park, beach, shopping."""
    category = category.strip().lower()
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of: {', '.join(CATEGORIES)}")

    if config.MOCK_MODE or config.MOCK_ATTRACTIONS:
        everything = find_by_name(load_mock("maps.json")["cities"], city)["attractions"]
        attractions = [item for item in everything if item["category"] == category]
        source = "mock data"
    else:
        attractions = places_near(city)[category]
        source = "OpenStreetMap"
    # Sample places look real in an otherwise real trip, so the answer says where they come from.
    return {"city": city, "attractions": attractions, "source": source}


@mcp.tool()
def travel_time(place_a: str, place_b: str, mode: str = "driving") -> dict:
    """Travel time between two places. mode is driving or walking.
    A place is a name, or better its coordinates as "latitude,longitude"."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of: {', '.join(MODES)}")

    start, end = find_place(place_a), find_place(place_b)
    if config.MOCK_MODE:
        # Roads are never straight, so we add 30% to the straight-line distance.
        km = distance_km(start, end) * 1.3
        minutes = km / SPEED_KMH[mode] * 60
    else:
        km, minutes = travel_time_real(start, end, mode)
    return {
        "from": place_a,
        "to": place_b,
        "mode": mode,
        "distance_km": round(km, 1),
        "minutes": round(minutes),
    }


if __name__ == "__main__":
    run_server(mcp)

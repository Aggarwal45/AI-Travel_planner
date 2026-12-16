# MCP server that offers three tools: geocode, find_attractions and travel_time.
# Mock mode reads maps.json (and hotels.json, so we can travel from a hotel).
# Real mode uses OpenStreetMap services. Only travel_time needs a key.

import math
import re

from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import USER_AGENT, fetch_json, find_by_name, geocode_real, load_mock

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

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# The main Overpass server is often too busy, so we keep a second one.
OVERPASS_BACKUP_URL = "https://overpass.kumi.systems/api/interpreter"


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
    """Send a query to Overpass, and try the backup server if the first one fails."""
    options = {"data": {"data": query}, "headers": {"User-Agent": USER_AGENT}}
    try:
        # No retries here: the second server is our retry, and it is faster.
        return fetch_json("POST", OVERPASS_URL, retries=0, **options)
    except RuntimeError:
        return fetch_json("POST", OVERPASS_BACKUP_URL, **options)


def find_attractions_real(city, category):
    place = geocode_real(city)
    key, value = CATEGORIES[category]
    near = f"(around:10000,{place['latitude']},{place['longitude']})"  # 10 km
    # Famous places have a Wikidata entry, so asking for it removes unknown ones.
    # Small places are stored as points (node), big ones as outlines (way).
    tags = f'["{key}"="{value}"]["name"]["wikidata"]'
    query = f"[out:json][timeout:25];(node{tags}{near};way{tags}{near};);out center tags 15;"

    attractions = []
    for item in ask_overpass(query)["elements"]:
        point = item.get("center", item)  # A way has its middle point in "center".
        attractions.append({
            "name": item["tags"].get("name:en", item["tags"]["name"]),
            "category": category,
            "latitude": point["lat"],
            "longitude": point["lon"],
        })
    return attractions


def travel_time_real(start, end, mode):
    """Return (kilometres, minutes) by road from OpenRouteService."""
    if not config.ORS_API_KEY:
        raise ValueError("ORS_API_KEY is missing. Add it to .env or use MOCK_MODE=true.")

    data = fetch_json(
        "GET",
        f"{config.ORS_BASE_URL}/v2/directions/{MODES[mode]}",
        headers={"Authorization": config.ORS_API_KEY},
        params={
            # This API wants longitude first, the opposite of most others.
            "start": f"{start['longitude']},{start['latitude']}",
            "end": f"{end['longitude']},{end['latitude']}",
        },
    )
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

    if config.MOCK_MODE:
        everything = find_by_name(load_mock("maps.json")["cities"], city)["attractions"]
        attractions = [item for item in everything if item["category"] == category]
    else:
        attractions = find_attractions_real(city, category)
    return {"city": city, "attractions": attractions}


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
    mcp.run()

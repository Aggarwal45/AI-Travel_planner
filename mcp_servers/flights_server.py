# MCP server that offers one tool: search_flights.
# Mock mode reads mock_data/flights.json. Real mode asks Google Flights through
# SerpApi. Both return the same fields, so agents cannot tell the difference.

from datetime import date as Date
from datetime import timedelta

from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import fetch_json, load_mock, run_server
from mcp_servers.tool_cache import ask_once

# WARNING keeps the terminal quiet. INFO would print a line for every call.
mcp = FastMCP("flights", log_level="WARNING")

# Google Flights needs airport codes, not city names.
AIRPORTS = {
    "delhi": "DEL",
    "mumbai": "BOM",
    "dubai": "DXB",
    "goa": "GOI,GOX",
    "singapore": "SIN",
    "paris": "CDG,ORY",
}


def search_mock(origin, destination, date, adults):
    day = Date.fromisoformat(date)
    flights = []
    for flight in load_mock("flights.json")["flights"]:
        same_route = (
            flight["origin"].lower() == origin.strip().lower()
            and flight["destination"].lower() == destination.strip().lower()
        )
        if same_route:
            # The mock file has times only, so every flight exists on every date.
            arrival_day = day + timedelta(days=flight["arrives_days_later"])
            flights.append({
                "airline": flight["airline"],
                "flight_number": flight["flight_number"],
                "departure": f"{day} {flight['departure_time']}",
                "arrival": f"{arrival_day} {flight['arrival_time']}",
                "duration_minutes": flight["duration_minutes"],
                "stops": flight["stops"],
                "total_price": flight["price_per_adult_inr"] * adults,
            })
    return flights


def airport_code(city):
    """Turn a city into its airport code. Codes like 'DEL' are accepted too."""
    city = city.strip()
    if city.lower() in AIRPORTS:
        return AIRPORTS[city.lower()]
    if len(city) == 3:
        return city.upper()
    raise ValueError(f"No airport code for '{city}'. Use a 3-letter code such as DEL.")


def search_real(origin, destination, date, adults):
    if not config.SERPAPI_API_KEY:
        raise ValueError("SERPAPI_API_KEY is missing. Add it to .env or use MOCK_MODE=true.")

    question = {
        "engine": "google_flights",
        "departure_id": airport_code(origin),
        "arrival_id": airport_code(destination),
        "outbound_date": date,
        "type": 2,  # 2 = one way
        "adults": adults,
        "currency": "INR",
    }
    data = ask_once("flights", question, lambda: fetch_json(
        "GET", "https://serpapi.com/search", params={**question, "api_key": config.SERPAPI_API_KEY}
    ))

    flights = []
    for option in data.get("best_flights", []) + data.get("other_flights", []):
        if "price" not in option:
            continue  # Without a price the budget agent cannot use it.
        # One option can have several legs, for example Delhi -> Doha -> Paris.
        first_leg = option["flights"][0]
        last_leg = option["flights"][-1]
        flights.append({
            "airline": first_leg["airline"],
            "flight_number": first_leg["flight_number"],
            "departure": first_leg["departure_airport"]["time"],
            "arrival": last_leg["arrival_airport"]["time"],
            "duration_minutes": option["total_duration"],
            "stops": len(option["flights"]) - 1,
            # For all adults together. The SerpApi docs do not say it, so we measured it:
            # the same 8 flights cost twice as much for 2 adults as for 1 (2026-12-16).
            "total_price": option["price"],
        })
    return flights


@mcp.tool()
def search_flights(origin: str, destination: str, date: str, adults: int = 1) -> dict:
    """Find one-way flights between two cities. date is YYYY-MM-DD.
    total_price is for all adults together. Times are local."""
    if adults < 1:
        raise ValueError("adults must be at least 1")
    Date.fromisoformat(date)  # Stops here with a clear error if the date is wrong.

    search = search_mock if config.MOCK_MODE else search_real
    return {"currency": "INR", "flights": search(origin, destination, date, adults)}


if __name__ == "__main__":
    run_server(mcp)

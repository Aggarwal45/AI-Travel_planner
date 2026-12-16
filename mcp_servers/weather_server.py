# MCP server that offers two tools: get_forecast and get_climate_average.
# A real forecast only exists for about two weeks ahead. For later dates we use
# the average of past years. "type" in the answer always says which one it is.
# Real mode uses Open-Meteo, which needs no key.

from datetime import date as Date
from datetime import timedelta

from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import fetch_json, find_by_name, geocode_real, load_mock, run_server
from mcp_servers.tool_cache import ask_once

mcp = FastMCP("weather", log_level="WARNING")

# Open-Meteo gives 16 days of forecast counting today, so 15 days after today.
MAX_DAYS_AHEAD = 15
YEARS_IN_AVERAGE = 5
DAILY_VALUES = "temperature_2m_max,temperature_2m_min,precipitation_sum"


def average(values):
    """Average of a list, skipping days with no measurement."""
    known = [value for value in values if value is not None]
    return round(sum(known) / len(known), 1)


def get_forecast_real(city, date):
    # We do not use Open-Meteo's own city search: it turns "Goa" into Genoa, Italy.
    place = geocode_real(city)
    question = {
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "daily": DAILY_VALUES,
        "timezone": "auto",
        "start_date": date,
        "end_date": date,
    }
    data = ask_once("forecast", question, lambda: fetch_json(
        "GET", "https://api.open-meteo.com/v1/forecast", params=question
    ))
    daily = data["daily"]
    return {
        "temp_max_c": daily["temperature_2m_max"][0],
        "temp_min_c": daily["temperature_2m_min"][0],
        "rain_mm": daily["precipitation_sum"][0],
    }


def get_climate_real(city, month):
    place = geocode_real(city)
    last_full_year = config.today().year - 1
    question = {
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "daily": DAILY_VALUES,
        "timezone": "auto",
        "start_date": f"{last_full_year - YEARS_IN_AVERAGE + 1}-01-01",
        "end_date": f"{last_full_year}-12-31",
    }
    data = ask_once("climate", question, lambda: fetch_json(
        "GET", "https://archive-api.open-meteo.com/v1/archive", params=question
    ))
    daily = data["daily"]

    # Keep only the days in the month we want. "2025-03-14"[5:7] is "03".
    days = [i for i, day in enumerate(daily["time"]) if int(day[5:7]) == month]
    rain = [daily["precipitation_sum"][i] or 0 for i in days]
    return {
        "temp_max_c": average([daily["temperature_2m_max"][i] for i in days]),
        "temp_min_c": average([daily["temperature_2m_min"][i] for i in days]),
        # A day counts as rainy from 1 mm, the usual limit in climate statistics.
        "rainy_days": round(sum(mm >= 1 for mm in rain) / YEARS_IN_AVERAGE, 1),
    }


@mcp.tool()
def get_forecast(city: str, date: str) -> dict:
    """Weather forecast for a city on one date (YYYY-MM-DD).
    Works from today up to 15 days ahead. For later dates use get_climate_average."""
    days_ahead = (Date.fromisoformat(date) - config.today()).days
    if days_ahead < 0 or days_ahead > MAX_DAYS_AHEAD:
        last_day = config.today() + timedelta(days=MAX_DAYS_AHEAD)
        raise ValueError(f"Forecasts exist from today to {last_day}. Use get_climate_average instead.")

    if config.MOCK_MODE:
        weather = find_by_name(load_mock("weather.json")["forecast"], city)
    else:
        weather = get_forecast_real(city, date)
    return {"type": "forecast", "city": city, "date": date, **weather}


@mcp.tool()
def get_climate_average(city: str, month: int) -> dict:
    """Typical weather for a city in a month (1-12), averaged over past years."""
    if month < 1 or month > 12:
        raise ValueError("month must be between 1 and 12")

    if config.MOCK_MODE:
        # JSON keys are always text, so month 3 is stored as "3".
        weather = find_by_name(load_mock("weather.json")["climate"], city)[str(month)]
    else:
        weather = get_climate_real(city, month)
    return {"type": "climate_average", "city": city, "month": month, **weather}


if __name__ == "__main__":
    run_server(mcp)

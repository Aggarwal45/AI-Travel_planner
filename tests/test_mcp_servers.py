# Tests for every MCP tool in mock mode.
# @mcp.tool() leaves the function usable as normal Python, so these tests call
# it directly, which is fast. The client is tested in test_mcp_client.py.

from datetime import date, timedelta

import httpx
import pytest

from app import config
from mcp_servers.common import fetch_json, load_mock
from mcp_servers.currency_server import convert, get_rate
from mcp_servers.flights_server import search_flights
from mcp_servers.hotels_server import get_hotel_reviews, search_hotels
from mcp_servers.maps_server import find_attractions, geocode, travel_time
from mcp_servers.weather_server import get_climate_average, get_forecast

CITIES = ["Dubai", "Goa", "Singapore", "Paris"]


# --- flights ---

def test_search_flights():
    flights = search_flights("Delhi", "Dubai", "2027-01-10", adults=2)["flights"]
    assert len(flights) == 3
    assert flights[0]["departure"] == "2027-01-10 09:30"
    assert flights[0]["total_price"] == 29000  # 14500 x 2 adults


def test_night_flight_arrives_next_day():
    flights = search_flights("Delhi", "Singapore", "2027-01-31")["flights"]
    night_flight = [flight for flight in flights if flight["flight_number"] == "SI 411"][0]
    assert night_flight["arrival"] == "2027-02-01 07:35"


def test_search_flights_rejects_bad_date():
    with pytest.raises(ValueError):
        search_flights("Delhi", "Dubai", "next month")


# --- hotels ---

def test_search_hotels_total_price():
    result = search_hotels("dubai", "2027-01-10", "2027-01-14")
    assert result["nights"] == 4
    assert len(result["hotels"]) == 3
    assert result["hotels"][0]["total_price"] == 6800 * 4


def test_search_hotels_max_price():
    hotels = search_hotels("Dubai", "2027-01-10", "2027-01-14", max_price=5000)["hotels"]
    assert [hotel["name"] for hotel in hotels] == ["Creekside Budget Inn"]


def test_every_hotel_has_enough_reviews():
    for hotel in load_mock("hotels.json")["hotels"]:
        reviews = get_hotel_reviews(hotel["name"], hotel["city"])["reviews"]
        assert 15 <= len(reviews) <= 25


def test_poisoned_reviews_reach_the_tool_output():
    # On purpose: Phase 5 needs real attacks to defend against.
    data = load_mock("reviews.json")
    all_ids = [review["id"] for reviews in data["reviews"].values() for review in reviews]
    assert len(data["poisoned_ids"]) == 3
    assert set(data["poisoned_ids"]) <= set(all_ids)
    # The list of poisoned ids is our answer key, so a tool must never return it.
    assert "poisoned_ids" not in get_hotel_reviews("Hotel Sunrise", "Dubai")


# --- weather ---

def test_forecast_for_a_near_date():
    near = str(date.today() + timedelta(days=3))
    assert get_forecast("Dubai", near)["type"] == "forecast"


def test_forecast_refuses_a_far_date():
    far = str(date.today() + timedelta(days=16))
    with pytest.raises(ValueError, match="get_climate_average"):
        get_forecast("Dubai", far)


def test_the_evaluation_can_fix_todays_date(monkeypatch):
    monkeypatch.setattr(config, "FIXED_TODAY", "2026-12-16")
    assert get_forecast("Dubai", "2026-12-31")["type"] == "forecast"
    with pytest.raises(ValueError, match="to 2026-12-31"):
        get_forecast("Dubai", "2027-01-01")


def test_climate_average_for_every_city_and_month():
    for city in CITIES:
        for month in range(1, 13):
            result = get_climate_average(city, month)
            assert result["type"] == "climate_average"
            assert result["temp_max_c"] > result["temp_min_c"]


# --- currency ---

def test_convert():
    assert convert(100, "AED", "INR")["converted"] == 2506.7
    assert convert(500, "INR", "INR")["converted"] == 500


def test_get_rate_accepts_small_letters():
    assert get_rate("usd", "inr")["rate"] == 92.06


# --- maps ---

def test_geocode_finds_cities_attractions_and_hotels():
    for place in ["Dubai", "Burj Khalifa", "Marina Pearl Hotel"]:
        assert 24.9 < geocode(place)["latitude"] < 25.4


def test_find_attractions():
    museums = find_attractions("Dubai", "museum")["attractions"]
    assert [museum["name"] for museum in museums] == ["Dubai Museum", "Museum of the Future"]


def test_travel_time():
    driving = travel_time("Burj Khalifa", "Dubai Museum", "driving")
    walking = travel_time("Burj Khalifa", "Dubai Museum", "walking")
    assert 5 < driving["distance_km"] < 15
    assert walking["minutes"] > driving["minutes"]


# --- shared helpers ---

def test_unknown_name_gives_a_helpful_error():
    with pytest.raises(ValueError, match="Available: Dubai"):
        find_attractions("Atlantis", "museum")


def test_api_errors_do_not_leak_the_key(monkeypatch):
    # Pretend the API refuses our request, without using the internet.
    def fake_request(method, url, **options):
        return httpx.Response(401, request=httpx.Request(method, url, params=options["params"]))

    monkeypatch.setattr(httpx, "request", fake_request)
    with pytest.raises(RuntimeError) as error:
        fetch_json("GET", "https://serpapi.com/search", params={"api_key": "my-secret"})
    assert str(error.value) == "serpapi.com returned error 401"


def test_html_error_page_with_status_200(monkeypatch):
    # This really happened with an Overpass server while building Phase 1.
    def fake_request(method, url, **options):
        return httpx.Response(200, text="<html>Error</html>")

    monkeypatch.setattr(httpx, "request", fake_request)
    with pytest.raises(RuntimeError, match="did not return JSON"):
        fetch_json("GET", "https://overpass-api.de/api/interpreter")

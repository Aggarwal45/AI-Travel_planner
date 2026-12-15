# Regression tests for a real problem: Open-Meteo's city search turned "Goa" into
# Genoa, Italy, without any error. We caught it while checking the API, before
# it reached our code. These tests make sure it cannot get in later, for example
# if someone changes how we look up cities.

import httpx
import pytest

from mcp_servers.common import geocode_real
from mcp_servers.maps_server import geocode
from mcp_servers.weather_server import get_forecast_real


def is_in_goa(latitude, longitude):
    """Goa is a small area on India's west coast. Genoa is at 44.4, 8.9."""
    return 14.8 < latitude < 15.9 and 73.6 < longitude < 74.4


def test_mock_geocode_finds_goa_in_india():
    place = geocode("Goa")
    assert is_in_goa(place["latitude"], place["longitude"])


def test_weather_uses_the_right_goa(monkeypatch):
    # Fake internet: each service gives the answer it really gave us.
    asked = {}

    def fake_request(method, url, **options):
        host = httpx.URL(url).host
        asked[host] = options["params"]
        if host == "nominatim.openstreetmap.org":
            return httpx.Response(200, json=[{"display_name": "Goa, India", "lat": "15.3", "lon": "74.09"}])
        if host == "geocoding-api.open-meteo.com":
            return httpx.Response(200, json={"results": [{"name": "Genoa", "latitude": 44.4, "longitude": 8.94}]})
        return httpx.Response(200, json={"daily": {
            "temperature_2m_max": [32], "temperature_2m_min": [20], "precipitation_sum": [0],
        }})

    monkeypatch.setattr(httpx, "request", fake_request)
    get_forecast_real("Goa", "2027-01-10")

    # What matters is which place we asked the weather for.
    weather_request = asked["api.open-meteo.com"]
    assert is_in_goa(weather_request["latitude"], weather_request["longitude"])


@pytest.mark.network
def test_real_geocode_finds_goa_in_india():
    place = geocode_real("Goa")
    assert "India" in place["name"]
    assert is_in_goa(place["latitude"], place["longitude"])

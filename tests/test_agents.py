# Tests for the flight, hotel and weather agents, one at a time.

import asyncio
from datetime import date, timedelta

import pytest

from app import llm
from app.agents.flight import flight_agent
from app.agents.hotel import hotel_agent
from app.agents.weather import weather_agent
from tests.fakes import FAKE_TOOLS, FakeLLM


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", FakeLLM)


def state_for(destination="Dubai", days_from_now=30, days=4):
    return {"trip_constraints": {
        "origin": "Delhi", "destination": destination, "days": days, "adults": 2,
        "start_date": str(date.today() + timedelta(days=days_from_now)),
        "budget": 80000, "currency": "INR",
    }}


def test_flight_agent_ignores_invented_and_repeated_choices():
    # The fake LLM answers 99, 2, 2. Only option 2 is real, and it counts once.
    flights = asyncio.run(flight_agent(state_for(), FAKE_TOOLS))["flight_results"]
    assert len(flights) == 1
    assert flights[0]["total_price"] == 17800 * 2  # price from the tool, for 2 adults
    assert flights[0]["reason"] == "good price"


def test_hotel_agent_uses_three_nights_for_four_days():
    hotels = asyncio.run(hotel_agent(state_for(), FAKE_TOOLS))["hotel_results"]
    assert hotels[0]["total_price"] == 3200 * 3


def test_hotel_agent_keeps_reviews_out_of_the_state():
    hotels = asyncio.run(hotel_agent(state_for(), FAKE_TOOLS))["hotel_results"]
    assert "reviews" not in hotels[0]


def test_one_day_trip_still_gets_a_hotel():
    hotels = asyncio.run(hotel_agent(state_for(days=1), FAKE_TOOLS))["hotel_results"]
    assert hotels[0]["total_price"] == 3200


def test_no_flights_means_no_llm_call():
    result = asyncio.run(flight_agent(state_for(destination="Atlantis"), FAKE_TOOLS))
    assert result == {"flight_results": [], "llm_calls": []}


def test_weather_agent_uses_the_forecast_for_a_near_trip():
    weather = asyncio.run(weather_agent(state_for(days_from_now=2), FAKE_TOOLS))["weather_info"]
    assert weather["type"] == "forecast"
    assert len(weather["days"]) == 4


def test_weather_agent_uses_climate_when_part_of_the_trip_is_too_far():
    weather = asyncio.run(weather_agent(state_for(days_from_now=13), FAKE_TOOLS))["weather_info"]
    assert weather["type"] == "climate_average"


class BrokenLLM(FakeLLM):
    async def ainvoke(self, messages):
        raise ConnectionError("a long technical message")


def test_failed_llm_call_gives_a_clear_error(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", BrokenLLM)
    with pytest.raises(RuntimeError, match="LLM call of flight_agent failed"):
        asyncio.run(flight_agent(state_for(), FAKE_TOOLS))

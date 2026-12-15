# Tests for the flight, hotel and weather agents, one at a time.

import asyncio
from datetime import date, timedelta

import pytest

from app import llm
from app.agents.flight import candidates, flight_agent, round_trips
from app.agents.hotel import hotel_agent
from app.agents.weather import weather_agent
from mcp_servers.flights_server import search_flights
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
    # Option 2 is the round trip with the shortest flights.
    assert flights[0]["outbound"]["flight_number"] == "GW 512"
    assert flights[0]["return"]["flight_number"] == "SI 102"
    assert flights[0]["total_price"] == (17800 + 13900) * 2  # for 2 adults
    assert flights[0]["reason"] == "good price"


def test_flight_home_is_on_the_last_day():
    state = state_for(days=4)
    flights = asyncio.run(flight_agent(state, FAKE_TOOLS))["flight_results"]
    last_day = date.today() + timedelta(days=30 + 3)
    assert flights[0]["return"]["departure"].startswith(str(last_day))


def test_round_trips_never_leave_before_arriving():
    there = [{"arrival": "2027-01-14 12:00", "total_price": 100}]
    back = [
        {"departure": "2027-01-14 08:00", "total_price": 50},
        {"departure": "2027-01-14 20:00", "total_price": 70},
    ]
    options = round_trips(there, back)
    assert [option["total_price"] for option in options] == [170]


def test_candidates_are_the_cheapest_the_fastest_and_the_longest_stay():
    there = search_flights("Delhi", "Dubai", "2027-01-14")["flights"]
    back = search_flights("Dubai", "Delhi", "2027-01-17")["flights"]
    found = [
        (trip["outbound"]["flight_number"], trip["return"]["flight_number"], trip["strengths"])
        for trip in candidates(round_trips(there, back))
    ]
    assert found == [
        ("SI 145", "SI 146", ["lowest price"]),
        ("GW 512", "SI 102", ["shortest flights"]),
        ("GW 512", "GW 511", ["most time at the destination"]),
    ]


def test_a_round_trip_that_wins_twice_is_one_candidate_with_two_strengths():
    trip = {
        "total_price": 1,
        "outbound": {"arrival": "2027-01-14 12:00", "duration_minutes": 60},
        "return": {"departure": "2027-01-17 12:00", "duration_minutes": 60},
    }
    assert len(candidates([trip])) == 1
    assert len(candidates([trip])[0]["strengths"]) == 3
    assert candidates([]) == []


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

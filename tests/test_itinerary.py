# Tests for the itinerary agent: which slots are free, which visits are dropped,
# and whether the plan has the right times and travel times.

import asyncio
from datetime import date, timedelta

import pytest

from app import llm
from app.agents.itinerary import Visit, free_periods, itinerary_agent, keep_valid_visits
from tests.fakes import FAKE_TOOLS, FakeLLM

START = date.today() + timedelta(days=30)
LAST = START + timedelta(days=3)


def flight(arrival=f"{START} 06:40", departure=f"{LAST} 21:45"):
    return {"outbound": {"arrival": arrival}, "return": {"departure": departure}}


def run(monkeypatch, fake=FakeLLM, flights=None, hotels=None, days=4):
    monkeypatch.setattr(llm, "get_llm", fake)
    state = {
        "user_query": "Plan 4 days in Dubai",
        "trip_constraints": {"destination": "Dubai", "start_date": str(START), "days": days},
        "flight_results": [flight()] if flights is None else flights,
        "hotel_results": [{"name": "Marina Pearl Hotel"}] if hotels is None else hotels,
        "weather_info": {"type": "climate_average"},
    }
    return asyncio.run(itinerary_agent(state, FAKE_TOOLS))


@pytest.mark.parametrize("arrival, expected", [
    ("07:30", ["morning", "afternoon", "evening"]),  # lands 2 hours before 09:30
    ("07:31", ["afternoon", "evening"]),
    ("12:00", ["afternoon", "evening"]),
    ("23:50", []),
])
def test_first_day_starts_two_hours_after_landing(arrival, expected):
    assert free_periods(START, flight(arrival=f"{START} {arrival}")) == expected


@pytest.mark.parametrize("departure, expected", [
    ("08:00", []),
    ("15:00", ["morning"]),  # the morning ends at 12:00, 3 hours before
    ("21:45", ["morning", "afternoon"]),
])
def test_last_day_ends_three_hours_before_takeoff(departure, expected):
    assert free_periods(LAST, flight(departure=f"{LAST} {departure}")) == expected


def test_a_flight_that_lands_the_next_day_leaves_the_first_day_empty():
    assert free_periods(START, flight(arrival=f"{START + timedelta(days=1)} 07:35")) == []


def test_visits_that_cannot_happen_are_dropped():
    good = Visit(day=1, period="evening", attraction=1, note="")
    bad = [
        Visit(day=1, period="morning", attraction=2, note=""),  # not free
        Visit(day=1, period="evening", attraction=2, note=""),  # slot already taken
        Visit(day=2, period="morning", attraction=1, note=""),  # place already visited
        Visit(day=2, period="morning", attraction=99, note=""),  # does not exist
        Visit(day=9, period="morning", attraction=2, note=""),  # no such day
    ]
    free = {1: ["evening"], 2: ["morning"]}
    assert keep_valid_visits([good] + bad, free, {1: {}, 2: {}}) == {(1, "evening"): good}


def test_plan_has_every_day_with_places_in_the_right_order(monkeypatch):
    plan = run(monkeypatch)["itinerary_plan"]
    assert [day["date"] for day in plan] == [str(START + timedelta(days=n)) for n in range(4)]
    # The fake LLM gives the afternoon first. The plan must start with the morning.
    assert [(slot["start"], slot["place"]) for slot in plan[1]["slots"]] == [
        ("09:30", "Burj Khalifa"), ("14:00", "Dubai Fountain"),
    ]
    assert plan[0]["slots"] == plan[2]["slots"] == plan[3]["slots"] == []


def test_travel_time_starts_at_the_hotel_and_then_goes_from_place_to_place(monkeypatch):
    slots = run(monkeypatch)["itinerary_plan"][1]["slots"]
    assert slots[0]["travel_minutes"] == 50  # Marina Pearl Hotel -> Burj Khalifa
    assert slots[1]["travel_minutes"] == 1  # Burj Khalifa -> Dubai Fountain


def test_works_without_a_flight_or_a_hotel(monkeypatch):
    slots = run(monkeypatch, flights=[], hotels=[])["itinerary_plan"][1]["slots"]
    assert slots[0]["travel_minutes"] is None
    assert slots[1]["travel_minutes"] == 1


def test_no_free_time_means_no_llm_call(monkeypatch):
    one_day = [flight(arrival=f"{START} 12:00", departure=f"{START} 18:00")]
    result = run(monkeypatch, flights=one_day, days=1)
    assert result["llm_calls"] == []
    assert result["itinerary_plan"] == [{"day": 1, "date": str(START), "slots": []}]


def test_the_llm_gets_the_free_slots_and_the_real_attractions(monkeypatch):
    prompts = []

    class ListeningLLM(FakeLLM):
        async def ainvoke(self, messages):
            prompts.append(messages)
            return await super().ainvoke(messages)

    run(monkeypatch, fake=ListeningLLM)
    assert '"4": ["morning", "afternoon"]' in prompts[0]
    assert "Burj Khalifa" in prompts[0]

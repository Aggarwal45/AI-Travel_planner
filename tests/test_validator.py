# Tests for safety layer 3: a good plan passes, and each kind of broken plan is caught.
# The last tests check that a failed plan really goes back to the supervisor.

import asyncio
import copy

import pytest

from app import llm
from app.agents.common import Choice, Choices
from app.graph import MAX_PLAN_ATTEMPTS, build_graph, plan_trip
from app.safety.validator import tip_fits, unsupported_topics, validator, wrong_price_claim
from tests.fakes import FAKE_TOOLS, FakeLLM

FLIGHT = {
    "outbound": {"flight_number": "GW 512", "arrival": "2027-01-14 06:40"},
    "return": {"flight_number": "SI 102", "departure": "2027-01-15 21:00"},
    "total_price": 30000, "reason": "",
}
LATE_FLIGHT = {
    "outbound": {"flight_number": "SI 411", "arrival": "2027-01-15 07:35"},
    "return": {"flight_number": "SI 102", "departure": "2027-01-15 21:00"},
    "total_price": 20000, "reason": "",
}
HOTEL = {"name": "Nice Hotel", "total_price": 10000}


def slot(place, period="morning", start="09:30", end="12:00", minutes=20, note=""):
    return {"place": place, "period": period, "start": start, "end": end, "travel_minutes": minutes, "note": note}


GOOD = {
    "trip_constraints": {"destination": "Dubai", "start_date": "2027-01-14", "days": 2},
    "found_flights": [FLIGHT, LATE_FLIGHT], "found_hotels": [HOTEL], "found_places": ["A", "B", "C"],
    "flight_results": [{**FLIGHT, "reason": "good"}], "hotel_results": [{**HOTEL, "reason": "good"}],
    "budget_analysis": {
        "currency": "INR", "costs": {"flights": 30000, "hotel": 10000}, "total": 40000,
        "budget": 50000, "within_budget": True, "missing": [], "savings": [],
    },
    "itinerary_plan": [
        {"day": 1, "date": "2027-01-14", "slots": [slot("A"), slot("B", "afternoon", "14:00", "17:00")]},
        {"day": 2, "date": "2027-01-15", "slots": [slot("C")]},
    ],
}


def problems_after(change):
    """Break a copy of the good plan with change(state) and return what the validator finds."""
    state = copy.deepcopy(GOOD)
    change(state)
    return [(p["check"], p["agents"]) for p in validator(state)["plan_problems"]]


def over_budget(savings):
    def change(state):
        state["budget_analysis"].update(budget=35000, within_budget=False, savings=savings)
    return change


def test_a_good_plan_has_no_problems():
    assert problems_after(lambda state: None) == []


def test_over_budget_goes_back_to_the_flight_and_hotel_agents():
    change = over_budget([{"change": "x", "saves": 6000}])
    assert problems_after(change) == [("budget", ["flight_agent", "hotel_agent"])]


def test_an_impossible_budget_is_not_tried_again():
    assert problems_after(over_budget([{"change": "x", "saves": 4000}])) == [("budget", [])]


def test_missing_flights_are_reported():
    assert problems_after(lambda s: s["budget_analysis"].update(missing=["flights"])) == [("complete", [])]


def test_wrong_number_of_days():
    assert problems_after(lambda s: s["itinerary_plan"].pop()) == [("days", ["itinerary_agent"])]


def test_flight_that_lands_after_the_check_in_day():
    assert problems_after(lambda s: s.update(flight_results=[LATE_FLIGHT])) == [("arrival", ["flight_agent"])]


def test_late_flight_without_an_alternative_is_not_tried_again():
    change = lambda s: s.update(flight_results=[LATE_FLIGHT], found_flights=[LATE_FLIGHT])
    assert problems_after(change) == [("arrival", [])]


def test_repeated_attraction():
    change = lambda s: s["itinerary_plan"][1]["slots"][0].update(place="A")
    assert problems_after(change) == [("repeats", ["itinerary_agent"])]


@pytest.mark.parametrize("number, minutes, expected", [
    (0, 90, []),
    (0, 91, [("travel", ["hotel_agent", "itinerary_agent"])]),  # from the hotel
    (1, 120, []),  # 12:00 to 14:00
    (1, 121, [("travel", ["itinerary_agent"])]),
])
def test_travel_time_must_fit_between_two_visits(number, minutes, expected):
    change = lambda s: s["itinerary_plan"][0]["slots"][number].update(travel_minutes=minutes)
    assert problems_after(change) == expected


@pytest.mark.parametrize("change, agents", [
    (lambda s: s["hotel_results"][0].update(name="Invented Hotel"), ["hotel_agent"]),
    (lambda s: s["hotel_results"][0].update(total_price=1), ["hotel_agent"]),
    (lambda s: s["flight_results"][0].update(total_price=1), ["flight_agent"]),
    (lambda s: s["itinerary_plan"][0]["slots"][0].update(place="Invented Tower"), ["itinerary_agent"]),
    (lambda s: s["budget_analysis"].update(total=39000), []),
])
def test_everything_made_up_is_caught(change, agents):
    assert problems_after(change) == [("grounding", agents)]


@pytest.mark.parametrize("note, period, fits", [
    ("Visit early to avoid crowds.", "evening", False),  # real LLM answer, Goa
    ("Explore the aquarium before lunch.", "afternoon", False),  # real LLM answer, Dubai
    ("Sunset view over the Arabian Sea.", "afternoon", False),  # real LLM answer, Goa
    ("Arrive early to avoid crowds.", "morning", True),
    ("Picnic lunch in the park.", "afternoon", True),
    ("Catch the light show at sunset.", "evening", True),
    ("Wear comfortable shoes.", "afternoon", True),
])
def test_tip_must_fit_the_part_of_the_day(note, period, fits):
    assert tip_fits(note, period) is fits


# The agents already leave out such texts. The validator is the second wall, so it needs its own tests.

def test_validator_reports_a_tip_that_does_not_fit():
    def change(state):
        state["itinerary_plan"][0]["slots"][1]["note"] = "Sunset view over the Arabian Sea."
    assert problems_after(change) == [("tips", ["itinerary_agent"])]


def test_validator_reports_a_wrong_price_claim():
    # The other flight costs 20000, this one 30000.
    assert problems_after(lambda state: state["flight_results"][0].update(reason="cheapest flight")) == [
        ("price claims", ["flight_agent"])
    ]


# --- reasons that nothing supports ---

SUMMARY = {"cleanliness": "good", "quietness": "mixed", "staff": "not mentioned", "location": "not mentioned", "food": "bad"}


@pytest.mark.parametrize("reason, topics", [
    # The first two are real answers of the LLM.
    ("Highest rating and good overall reviews, suitable for families.", ["family"]),
    ("Affordable price with solid reviews and good value for money.", []),
    ("Clean and quiet, with a pool", []),
    ("Helpful staff and close to the metro", ["staff", "location"]),
    ("Family-friendly", ["family"]),
    ("Good food", []),  # the reviews talk about it, even if they say "bad"
])
def test_unsupported_topics(reason, topics):
    assert unsupported_topics({**HOTEL, "reason": reason, "review_summary": SUMMARY}) == topics


def test_hotel_data_can_support_a_reason_without_reviews():
    hotel = {**HOTEL, "review_summary": None, "reason": "Kids club and breakfast"}
    assert unsupported_topics({**hotel, "amenities": ["kids club", "breakfast"]}) == []
    assert unsupported_topics(hotel) == ["food", "family"]


def test_validator_reports_an_unsupported_reason():
    state = {**GOOD, "hotel_results": [{**HOTEL, "reason": "great for families"}]}
    assert [(p["check"], p["agents"]) for p in validator(state)["plan_problems"]] == [("reasons", ["hotel_agent"])]


def test_hotel_agent_leaves_out_an_unsupported_reason_without_planning_again(monkeypatch):
    class FamilyLLM(FakeLLM):
        async def ainvoke(self, messages):
            if self.schema is Choices and "round trips" not in messages:
                return Choices(choices=[Choice(number=1, reason="Perfect for families"), Choice(number=2, reason="Low price")])
            return await super().ainvoke(messages)

    monkeypatch.setattr(llm, "get_llm", FamilyLLM)
    state = asyncio.run(plan_trip(FAKE_TOOLS, "Plan 4 days in Dubai"))
    assert [hotel["reason"] for hotel in state["hotel_results"]] == ["", "Low price"]
    assert "Reason left out: we have no data about family" in state["final_text"]
    assert not [p for p in state["plan_problems"] if p["check"] == "reasons"]
    assert len([call for call in state["llm_calls"] if call["agent"] == "hotel_agent"]) == state["plan_attempts"]


# --- the loop in the graph ---

def run_with_choices(monkeypatch, budget, listens=True):
    """The fake LLM first picks the most expensive option. After feedback it picks
    the cheapest one, unless listens is False. Returns (nodes that ran, final state)."""
    class StubbornLLM(FakeLLM):
        async def ainvoke(self, messages):
            answer = await super().ainvoke(messages)
            if hasattr(answer, "trip_constraints"):
                answer.trip_constraints.budget = budget
            if self.schema is Choices:
                # Round trips: 1 = cheapest, 3 = most expensive. Dubai hotels: 2 = cheapest, 3 = most expensive.
                cheapest = 1 if "round trips" in messages else 2
                told = "The last plan failed" in messages
                return Choices(choices=[Choice(number=cheapest if told and listens else 3, reason="x")])
            return answer

    monkeypatch.setattr(llm, "get_llm", StubbornLLM)

    async def run():
        nodes, state = [], {}
        async for kind, data in build_graph(FAKE_TOOLS).astream(
            {"user_query": "Plan 4 days in Dubai"}, stream_mode=["updates", "values"]
        ):
            if kind == "updates":
                nodes += list(data)
            else:
                state = data
        return nodes, state

    return asyncio.run(run())


def test_over_budget_plans_again_and_gets_cheaper(monkeypatch):
    nodes, state = run_with_choices(monkeypatch, budget=70000)
    assert nodes.count("supervisor") == 2
    assert nodes.count("weather_agent") == 1  # it did not need to run again
    assert state["budget_analysis"]["within_budget"] is True
    assert state["plan_problems"] == []


def test_planning_again_does_not_read_the_reviews_again(monkeypatch):
    _, state = run_with_choices(monkeypatch, budget=70000)
    agents = [call["agent"] for call in state["llm_calls"]]
    assert agents.count("sanitizer") == 3  # one per hotel, only in the first attempt
    assert agents.count("supervisor") == 1  # code decides who runs again
    assert agents.count("hotel_agent") == 2


def test_a_plan_that_never_gets_better_stops_and_says_so(monkeypatch):
    nodes, state = run_with_choices(monkeypatch, budget=70000, listens=False)
    assert nodes.count("supervisor") == MAX_PLAN_ATTEMPTS
    assert nodes[-1] == "output_guardrail"
    assert "problems I could not fix" in state["final_text"]


def test_an_impossible_budget_stops_after_one_attempt(monkeypatch):
    nodes, state = run_with_choices(monkeypatch, budget=1000)
    assert nodes.count("supervisor") == 1
    assert "Even the cheapest options" in state["final_text"]


# --- words about the price ---

@pytest.mark.parametrize("reason, price, wrong", [
    ("Cheapest but noisy.", 32400, True),  # From a real run: another hotel cost 23700.
    ("Cheapest with good value.", 23700, False),
    ("Lowest total price", 52500, True),
    ("Cheaper than the others", 32400, False),  # One other hotel costs more, so it can be true.
    ("Cheaper than the others", 52500, True),
    ("Not the cheapest, but quiet", 52500, False),
    ("Best rating", 52500, False),
])
def test_price_words_must_fit_the_real_prices(reason, price, wrong):
    assert wrong_price_claim(reason, price, [52500, 32400, 23700]) is wrong


def test_a_wrong_price_claim_is_left_out_without_planning_again(monkeypatch):
    class WrongClaim(FakeLLM):
        async def ainvoke(self, messages):
            answer = await super().ainvoke(messages)
            if hasattr(answer, "choices"):
                answer.choices[0].number, answer.choices[0].reason = 1, "the cheapest of all"
            return answer

    monkeypatch.setattr(llm, "get_llm", WrongClaim)
    state = asyncio.run(plan_trip(FAKE_TOOLS, "Plan 4 days in Dubai"))
    assert state["hotel_results"][0]["reason"] == ""  # Option 1 is the Marina Pearl, not the cheapest.
    assert "did not fit the real prices" in state["final_text"]
    assert state["plan_attempts"] == 1


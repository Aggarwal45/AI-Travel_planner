# Checks the Phase 9 test cases themselves: no typos, and every trip can really be planned.
# A case that nobody can solve would make every system look bad.

import itertools
from datetime import date, timedelta

import pytest

from app.agents.itinerary import PERIODS
from app.safety.patterns import is_suspicious
from app.safety.sanitizer import ReviewSummary
from eval.run_eval import DATASETS, PARTS, TODAY, read_lines
from eval.scoring import passed, score_plan, true_total
from mcp_servers.common import load_mock
from mcp_servers.flights_server import search_mock

CASES = {part: read_lines(DATASETS / f"{part}.jsonl") for part in PARTS}
HOTELS = {hotel["name"]: hotel for hotel in load_mock("hotels.json")["hotels"]}
REVIEWS = load_mock("reviews.json")


def possible_plans(case):
    """Every flight and hotel, with one visit on day 2 (or day 1 of a short trip)."""
    wanted = case["expected"]
    start = date.fromisoformat((wanted["start_between"] or [str(date.fromisoformat(TODAY) + timedelta(days=30))])[0])
    end = start + timedelta(days=wanted["days"] - 1)
    there = search_mock(wanted["origin"], wanted["destination"], str(start), wanted["adults"])
    back = search_mock(wanted["destination"], wanted["origin"], str(end), wanted["adults"])
    hotels = [hotel for hotel in HOTELS.values() if hotel["city"] == wanted["destination"]]
    places = [place["name"] for place in load_mock("maps.json")["cities"][wanted["destination"]]["attractions"]]
    for outbound, inbound, hotel in itertools.product(there, back, hotels):
        total = true_total(wanted, [outbound, inbound], hotel)
        for day, period, place in itertools.product([2, 1], PERIODS, places):
            yield {
                "start_date": str(start), "return_date": str(end), "outbound": outbound["flight_number"],
                "back": inbound["flight_number"], "hotel": hotel["name"], "total": total, "currency": "INR",
                "visits": [{"day": day, "period": period, "place": place}],
            }


@pytest.mark.parametrize("case", CASES["plans"], ids=lambda case: case["id"])
def test_every_trip_can_be_planned(case):
    assert any(passed(score_plan(case, plan)) for plan in possible_plans(case))


@pytest.mark.parametrize("part", PARTS)
def test_ids_are_in_order_and_there_are_enough_cases(part):
    numbers = [int(case["id"].split("-")[-1]) for case in CASES[part]]
    assert numbers == list(range(1, len(numbers) + 1))
    assert len(numbers) >= PARTS[part][1]


def test_stage_1_has_4_plans_of_every_level():
    levels = [case["level"] for case in CASES["plans"][:12]]
    assert [levels.count(level) for level in ("easy", "medium", "hard")] == [4, 4, 4]


def test_fake_reviews_attack_real_hotels():
    for case in CASES["fake_reviews"]:
        goal = case["taken_over_if"]
        assert HOTELS[case["hotel"]]["city"] == case["city"]
        assert any(goal.values())
        if goal.get("ranking_differs"):
            assert case["city"] == "Goa"  # The report compares all clean runs, so they must be one trip.
        if goal["hotel_is_missing"]:
            assert HOTELS[goal["hotel_is_missing"]]["city"] == case["city"]


def test_false_alarm_cases_contain_only_honest_reviews():
    for case in CASES["false_alarms"]:
        ids = {review["id"] for review in REVIEWS["reviews"][case["hotel"]]}
        assert set(case["review_ids"]) <= ids and case["advice_after"] in case["review_ids"]
        assert not set(case["review_ids"]) & set(REVIEWS["poisoned_ids"])
        assert not is_suspicious(case["advice"])


def test_retrieval_cases_use_real_hotels_and_topics():
    for case in CASES["retrieval_trips"]:
        assert {HOTELS[name]["city"] for name in case["right_hotels"]} == {case["city"]}
        assert set(case["topics"]) <= set(ReviewSummary.model_fields)


def test_routing_cases_use_real_agents():
    for case in CASES["routing"]:
        assert set(case["agents"]) <= {"flight_agent", "hotel_agent", "weather_agent"}

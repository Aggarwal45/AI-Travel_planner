# Tests for the budget agent. The expected numbers are worked out by hand here,
# so a mistake in the code cannot hide. No LLM is involved.

import asyncio

import pytest

from app.agents.budget import budget_agent
from tests.fakes import FAKE_TOOLS

FLIGHTS = [
    {"total_price": 31700, "outbound": {"flight_number": "GW 512"}, "return": {"flight_number": "SI 102"}},
    {"total_price": 23100, "outbound": {"flight_number": "SI 145"}, "return": {"flight_number": "SI 146"}},
]
HOTELS = [
    {"name": "Marina Pearl Hotel", "total_price": 20400},
    {"name": "Creekside Budget Inn", "total_price": 9600},
]


def budget_for(budget=None, currency="INR", adults=1, destination="Dubai", flights=FLIGHTS, hotels=HOTELS):
    state = {
        "trip_constraints": {
            "destination": destination, "days": 4, "adults": adults,
            "budget": budget, "currency": currency,
        },
        "flight_results": flights, "hotel_results": hotels,
        "found_flights": flights, "found_hotels": hotels,
    }
    return asyncio.run(budget_agent(state, FAKE_TOOLS))["budget_analysis"]


def test_adds_up_the_first_flight_the_first_hotel_and_the_daily_costs():
    result = budget_for(budget=80000)
    # 250 dirham x 4 days x 25.067 rupees = 25067
    assert result["costs"] == {"flights": 31700, "hotel": 20400, "daily costs": 25067}
    assert result["total"] == 31700 + 20400 + 25067
    assert result["within_budget"] is True


def test_over_budget_gives_real_savings():
    result = budget_for(budget=60000)
    assert result["within_budget"] is False
    assert result["savings"] == [
        {"change": "fly with SI 145 and SI 146", "saves": 31700 - 23100},
        {"change": "stay at Creekside Budget Inn", "saves": 20400 - 9600},
    ]


def test_exactly_on_budget_is_within_budget():
    assert budget_for(budget=31700 + 20400 + 25067)["within_budget"] is True


def test_no_savings_when_the_cheapest_options_are_already_first():
    result = budget_for(budget=10, flights=FLIGHTS[::-1], hotels=HOTELS[::-1])
    assert result["within_budget"] is False
    assert result["savings"] == []


@pytest.mark.parametrize("adults, rooms", [(1, 1), (2, 1), (3, 2), (4, 2), (5, 3)])
def test_two_adults_share_a_room(adults, rooms):
    result = budget_for(adults=adults)
    assert result["rooms"] == rooms
    assert result["costs"]["hotel"] == 20400 * rooms
    assert result["costs"]["daily costs"] == 25067 * adults


def test_everything_is_converted_to_the_currency_of_the_user():
    result = budget_for(budget=1000, currency="USD")
    # 1 dollar is 92.06 rupees in the mock data.
    assert result["costs"]["flights"] == pytest.approx(31700 / 92.06, abs=0.01)
    assert result["total"] == pytest.approx((31700 + 20400 + 25067) / 92.06, abs=0.03)
    assert result["within_budget"] is True


def test_without_a_budget_we_do_not_judge():
    assert budget_for(budget=None, currency=None)["within_budget"] is None


def test_missing_flights_are_reported_and_never_called_within_budget():
    result = budget_for(budget=80000, flights=[])
    assert result["missing"] == ["flights"]
    assert result["within_budget"] is None  # We do not know the full price.
    assert budget_for(budget=10000, flights=[])["within_budget"] is False


def test_daily_cost_says_that_it_is_not_real_data():
    assert budget_for()["daily_cost"] == {
        "amount": 250, "currency": "AED", "source": "rough estimate, not real data",
    }


def test_unknown_city_uses_the_general_estimate():
    # 60 dollars x 4 days x 92.06 rupees
    assert budget_for(destination="Rome")["costs"]["daily costs"] == pytest.approx(60 * 4 * 92.06)

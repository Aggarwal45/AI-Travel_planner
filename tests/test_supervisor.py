# Tests for the supervisor and for running only the agents it selected.
# The fake LLM answers what we tell it to. So these tests check our routing,
# not whether the real LLM selects well.

import asyncio
from datetime import date, timedelta
from typing import get_args

import pytest

from app import llm
from app.agents import supervisor as supervisor_module
from app.agents.supervisor import SupervisorDecision, fill_defaults, supervisor
from app.graph import AGENTS, build_graph
from app.state import TripConstraints
from tests.fakes import FAKE_TOOLS, FakeLLM

ALL_AGENTS = ["flight_agent", "hotel_agent", "weather_agent"]
NOTHING_SAID = {
    "origin": None, "destination": "Goa", "start_date": None,
    "days": None, "adults": None, "budget": None, "currency": None,
}


def use_decision(monkeypatch, selected_agents, destination="Dubai"):
    """Make the fake LLM select these agents. Returns the list of prompts it received."""
    prompts = []

    class ChoosingLLM(FakeLLM):
        async def ainvoke(self, messages):
            if self.schema is not SupervisorDecision:
                return await super().ainvoke(messages)
            prompts.append(messages[0][1])
            return SupervisorDecision(
                trip_constraints=TripConstraints(**{**NOTHING_SAID, "destination": destination}),
                selected_agents=selected_agents,
                reasoning="because",
            )

    monkeypatch.setattr(llm, "get_llm", ChoosingLLM)
    return prompts


def visited_nodes(user_query="a request"):
    """Run the graph and return the nodes that ran, and the final state."""
    async def run():
        nodes, state = [], {}
        async for kind, data in build_graph(FAKE_TOOLS).astream(
            {"user_query": user_query}, stream_mode=["updates", "values"]
        ):
            if kind == "updates":
                nodes += list(data)
            else:
                state = data
        return nodes, state

    return asyncio.run(run())


@pytest.mark.parametrize("selected", [
    ["weather_agent"],
    ["flight_agent", "weather_agent"],
    ["hotel_agent", "hotel_agent"],  # named twice, must still run once
])
def test_only_selected_agents_run_and_join_runs_once(monkeypatch, selected):
    use_decision(monkeypatch, selected)
    nodes, state = visited_nodes()
    assert nodes[:2] == ["input_guardrail", "supervisor"]
    assert sorted(nodes[2:-2]) == sorted(set(selected))
    assert nodes[-2:] == ["join", "output_guardrail"]
    assert state["reasoning"] == "because"
    assert state["plan_attempts"] == 1


def test_a_whole_trip_also_gets_a_budget_and_then_an_itinerary(monkeypatch):
    use_decision(monkeypatch, ALL_AGENTS)
    nodes, state = visited_nodes()
    assert sorted(nodes[2:5]) == ALL_AGENTS  # at the same time, so in any order
    assert nodes[5:] == ["join", "budget_agent", "itinerary_agent", "validator", "output_guardrail"]
    assert "budget_analysis" in state and "itinerary_plan" in state


def test_agents_that_did_not_run_leave_no_results(monkeypatch):
    use_decision(monkeypatch, ["weather_agent"])
    _, state = visited_nodes()
    assert "weather_info" in state
    assert "flight_results" not in state and "hotel_results" not in state


def test_no_selected_agent_ends_the_graph(monkeypatch):
    use_decision(monkeypatch, [])
    nodes, state = visited_nodes()
    assert nodes == ["input_guardrail", "supervisor", "output_guardrail"]
    assert "None of my agents can help" in state["final_text"]


def test_missing_destination_gives_a_clear_error(monkeypatch):
    use_decision(monkeypatch, ALL_AGENTS, destination=None)
    with pytest.raises(ValueError, match="could not find a destination"):
        visited_nodes()


def test_planning_again_runs_only_the_agents_that_can_fix_it_without_the_llm(monkeypatch):
    prompts = use_decision(monkeypatch, ALL_AGENTS)
    problems = [
        {"check": "budget", "message": "", "agents": ["flight_agent", "hotel_agent"]},
        {"check": "travel", "message": "", "agents": ["hotel_agent", "itinerary_agent"]},
    ]
    result = asyncio.run(supervisor({"user_query": "a request", "plan_attempts": 1, "plan_problems": problems}))
    # The itinerary agent is not in the list: it always runs again after the budget.
    assert result == {"selected_agents": ["flight_agent", "hotel_agent"], "plan_attempts": 2}
    assert prompts == []


@pytest.mark.parametrize("today, next_monday", [
    (date(2026, 12, 15), "Monday 2026-12-21"),  # a Tuesday
    (date(2026, 12, 20), "Monday 2026-12-21"),  # a Sunday
    (date(2026, 12, 21), "Monday 2026-12-28"),  # a Monday: next week, not today
])
def test_prompt_tells_the_llm_when_next_week_starts(monkeypatch, today, next_monday):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(today.year, today.month, today.day)

    monkeypatch.setattr(supervisor_module, "date", FixedDate)
    prompts = use_decision(monkeypatch, ALL_AGENTS)
    asyncio.run(supervisor({"user_query": "a request"}))
    assert f'"Next week" starts on {next_monday}' in prompts[0]


def test_supervisor_can_select_exactly_the_agents_in_the_graph():
    # The names are written in two files. This fails if somebody changes only one.
    list_type = SupervisorDecision.model_fields["selected_agents"].annotation
    assert set(get_args(get_args(list_type)[0])) == set(AGENTS)


def test_fill_defaults_lists_every_assumption():
    filled, assumptions = fill_defaults(NOTHING_SAID, ALL_AGENTS)
    assert filled["origin"] == "Delhi"
    assert filled["days"] == 3
    assert len(assumptions) == 4


def test_fill_defaults_for_weather_assumes_no_origin_or_adults():
    filled, assumptions = fill_defaults(NOTHING_SAID, ["weather_agent"])
    assert filled["origin"] is None and filled["adults"] is None
    assert len(assumptions) == 2  # only the start date and the number of days


def test_fill_defaults_keeps_what_the_user_said():
    said = {
        "origin": "Mumbai", "destination": "Goa", "days": 5, "adults": 2,
        "start_date": str(date.today() + timedelta(days=10)),
        "budget": None, "currency": None,
    }
    assert fill_defaults(said, ALL_AGENTS) == (said, [])


def test_fill_defaults_assumes_rupees_for_a_budget_without_a_currency():
    filled, assumptions = fill_defaults({**NOTHING_SAID, "budget": 80000}, ALL_AGENTS)
    assert filled["currency"] == "INR"
    assert "the budget is in INR" in assumptions


def test_fill_defaults_replaces_a_past_date():
    filled, _ = fill_defaults({**NOTHING_SAID, "start_date": "2020-01-01"}, ALL_AGENTS)
    assert filled["start_date"] > str(date.today())

# Tests that the graph runs from start to end and fills in the state.
# It uses the fakes from tests/fakes.py. It checks our code, not how clever
# the model is.

import asyncio

import pytest

from app import llm
from app.graph import build_graph
from tests.fakes import FAKE_TOOLS, FakeLLM

@pytest.fixture
def fake_llm(monkeypatch):
    # monkeypatch swaps get_llm for our fake during one test only.
    monkeypatch.setattr(llm, "get_llm", FakeLLM)


def test_graph_fills_the_state(fake_llm):
    graph = build_graph(FAKE_TOOLS)
    state = asyncio.run(graph.ainvoke({"user_query": "Plan 4 days in Dubai, budget 80000 INR"}))

    assert state["trip_constraints"]["destination"] == "Dubai"
    assert state["flight_results"][0]["outbound"]["flight_number"] == "GW 512"
    assert state["hotel_results"][0]["name"] == "Creekside Budget Inn"
    assert state["weather_info"]["type"] == "climate_average"
    assert state["budget_analysis"]["total"] == 31700 + 9600 + 25067
    assert state["budget_analysis"]["within_budget"] is True
    assert len(state["itinerary_plan"]) == 4

    # The reducer joined the lists: no agent removed another agent's entry.
    agents = [call["agent"] for call in state["llm_calls"]]
    assert sorted(agents) == [
        "flight_agent", "hotel_agent", "input_guardrail", "itinerary_agent",
        "sanitizer", "sanitizer", "sanitizer", "supervisor",
    ]

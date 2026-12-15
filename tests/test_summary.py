# Tests that the text is right for a full trip, a single question and awkward results.

import asyncio

from app import llm
from app.graph import build_graph
from app.summary import budget_lines, render_run_info
from tests.fakes import FAKE_TOOLS, FakeLLM


def final_state(monkeypatch, user_query):
    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    return asyncio.run(build_graph(FAKE_TOOLS).ainvoke({"user_query": user_query}))


def test_a_whole_trip_shows_every_part(monkeypatch):
    text = final_state(monkeypatch, "Plan 4 days in Dubai")["final_text"]
    for part in ["Flights:", "Hotels:", "Weather:", "Total: INR 66,367", "Day 4", "Burj Khalifa"]:
        assert part in text


def test_a_weather_question_shows_only_the_weather(monkeypatch):
    text = final_state(monkeypatch, "Weather in Dubai?")["final_text"]
    assert "Weather:" in text
    for part in ["Flights:", "Hotels:", "Budget", "Day by day"]:
        assert part not in text


def test_run_info_shows_flags_and_llm_calls(monkeypatch):
    text = render_run_info(final_state(monkeypatch, "Plan 4 days in Dubai"))
    assert "reviews of Hotel Sunrise: review DS08" in text
    assert "sanitizer (" in text


def test_over_budget_and_missing_flights_are_shown():
    text = "\n".join(budget_lines({
        "currency": "INR", "costs": {"hotel": 900}, "total": 900, "budget": 500, "rooms": 1,
        "daily_cost": {"amount": 1, "currency": "INR", "source": "rough estimate, not real data"},
        "within_budget": False, "missing": ["flights"],
        "savings": [{"change": "stay at B", "saves": 100}],
    }))
    assert "Over your budget of INR 500" in text
    assert "because we found none: flights" in text
    assert "Save INR 100: stay at B" in text
    assert "rough estimate, not real data" in text

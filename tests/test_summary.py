# Tests that printing works for a full trip, a single question and awkward results.

import asyncio

from app import llm
from app.graph import build_graph
from app.summary import print_budget, print_summary
from tests.fakes import FAKE_TOOLS, FakeLLM


def printed(monkeypatch, capsys, user_query):
    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    print_summary(asyncio.run(build_graph(FAKE_TOOLS).ainvoke({"user_query": user_query})))
    return capsys.readouterr().out


def test_a_whole_trip_shows_every_part(monkeypatch, capsys):
    text = printed(monkeypatch, capsys, "Plan 4 days in Dubai")
    for part in ["Flights:", "Hotels:", "Weather:", "Total: INR 66,367", "Day 4", "Burj Khalifa"]:
        assert part in text


def test_a_weather_question_shows_only_the_weather(monkeypatch, capsys):
    text = printed(monkeypatch, capsys, "Weather in Dubai?")
    assert "Weather:" in text
    for part in ["Flights:", "Hotels:", "Budget", "Day by day"]:
        assert part not in text


def test_over_budget_and_missing_flights_are_shown(capsys):
    print_budget({
        "currency": "INR", "costs": {"hotel": 900},
        "daily_cost": {"amount": 1, "currency": "INR", "source": "rough estimate, not real data"}, "total": 900, "budget": 500, "rooms": 1,
        "within_budget": False, "missing": ["flights"],
        "savings": [{"change": "stay at B", "saves": 100}],
    })
    text = capsys.readouterr().out
    assert "Over your budget of INR 500" in text
    assert "because we found none: flights" in text
    assert "Save INR 100: stay at B" in text
    assert "rough estimate, not real data" in text

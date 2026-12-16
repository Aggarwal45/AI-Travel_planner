# Tests for recording a trip and replaying it without the LLM.

import asyncio
import json
import tempfile
from pathlib import Path

import pytest
from langchain_core.tools import ToolException
from langgraph.checkpoint.memory import InMemorySaver

from app import config, llm, llm_replay, planner
from app.graph import build_graph, plan_trip
from app.measurement import start_measurement
from tests.fakes import FAKE_TOOLS, FakeLLM

QUERY = "Plan 4 days in Dubai"

# The recording of one real trip. Saved here before the fixture below swaps the path.
REAL_RECORDING = llm_replay.RECORDING_FILE


class ForbiddenLLM(FakeLLM):
    async def ainvoke(self, messages):
        raise ConnectionError("A replay must never call the LLM")


def run(monkeypatch, mode, query=QUERY, fake=FakeLLM):
    monkeypatch.setattr(config, "LLM_REPLAY", mode)
    monkeypatch.setattr(llm, "get_llm", fake)
    return asyncio.run(plan_trip(FAKE_TOOLS, query))


@pytest.fixture(autouse=True)
def temporary_recording(monkeypatch):
    # Fake replies must never replace the real recording.
    with tempfile.TemporaryDirectory() as folder:
        monkeypatch.setattr(llm_replay, "RECORDING_FILE", Path(folder) / "recordings" / "trip.json")
        yield


def test_replay_gives_the_same_trip_without_the_llm(monkeypatch):
    recorded = run(monkeypatch, "record")
    replayed = run(monkeypatch, "replay", fake=ForbiddenLLM)
    for key in ["trip_constraints", "flight_results", "hotel_results", "weather_info", "budget_analysis", "itinerary_plan"]:
        assert replayed[key] == recorded[key]
    assert [call["source"] for call in replayed["llm_calls"]] == ["recording"] * 8


def test_replay_can_run_more_than_once(monkeypatch):
    run(monkeypatch, "record")
    run(monkeypatch, "replay", fake=ForbiddenLLM)
    run(monkeypatch, "replay", fake=ForbiddenLLM)


def test_two_visitors_at_the_same_moment_do_not_share_replies(monkeypatch):
    run(monkeypatch, "record")
    monkeypatch.setattr(config, "LLM_REPLAY", "replay")
    monkeypatch.setattr(llm, "get_llm", ForbiddenLLM)

    async def five_visitors():
        graph = build_graph(FAKE_TOOLS, InMemorySaver())
        return await asyncio.gather(*[planner.start(graph, QUERY, f"visitor-{n}") for n in range(5)])

    trips = asyncio.run(five_visitors())
    assert all(trip["review"] for trip in trips)
    assert len({trip["state"]["budget_analysis"]["total"] for trip in trips}) == 1


def test_a_replayed_trip_continues_after_a_service_failed(monkeypatch):
    run(monkeypatch, "record")
    monkeypatch.setattr(config, "LLM_REPLAY", "replay")
    monkeypatch.setattr(llm, "get_llm", ForbiddenLLM)

    class Broken:
        async def ainvoke(self, arguments):
            raise ToolException("down")

    memory = InMemorySaver()

    async def visitor(step, *arguments, **broken_tools):
        return await step(build_graph({**FAKE_TOOLS, **broken_tools}, memory), *arguments)

    # Two separate asyncio.run calls, like two separate requests to the API.
    with pytest.raises(ToolException):
        asyncio.run(visitor(planner.start, QUERY, "trip", search_flights=Broken()))
    assert asyncio.run(visitor(planner.carry_on, "trip"))["review"]


def test_replay_refuses_another_request(monkeypatch):
    run(monkeypatch, "record")
    with pytest.raises(ValueError, match="only works for this request"):
        run(monkeypatch, "replay", query="Plan 4 days in Goa", fake=ForbiddenLLM)


@pytest.mark.parametrize("change", [
    lambda text: f"  {text}\n", lambda text: f"`{text}`", lambda text: text.replace(" ", "  ") + ".",
])
def test_replay_accepts_a_copied_request(monkeypatch, change):
    # Found by using the page: one extra character gave 400.
    run(monkeypatch, "record")
    run(monkeypatch, "replay", query=change(QUERY), fake=ForbiddenLLM)


def test_replay_after_a_restart_says_what_is_wrong(monkeypatch):
    monkeypatch.setattr(config, "LLM_REPLAY", "replay")
    llm_replay.current_trip.set({})
    with pytest.raises(ValueError, match="no reply left"):
        asyncio.run(llm.ask_llm("hotel_agent", None, "a question"))


def test_replay_without_a_recording_says_what_to_do(monkeypatch):
    with pytest.raises(ValueError, match="no recording yet"):
        run(monkeypatch, "replay", fake=ForbiddenLLM)


def test_replay_stops_when_an_agent_has_no_reply_left(monkeypatch):
    run(monkeypatch, "record")
    monkeypatch.setattr(config, "LLM_REPLAY", "replay")
    llm_replay.start_trip(QUERY)
    with pytest.raises(ValueError, match="no reply left for new_agent"):
        asyncio.run(llm.ask_llm("new_agent", None, "a question"))


def test_failed_trip_keeps_the_old_recording(monkeypatch):
    run(monkeypatch, "record")
    before = llm_replay.RECORDING_FILE.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError):
        run(monkeypatch, "record", fake=ForbiddenLLM)
    assert llm_replay.RECORDING_FILE.read_text(encoding="utf-8") == before


def test_off_saves_nothing(monkeypatch):
    run(monkeypatch, "off")
    assert not llm_replay.RECORDING_FILE.exists()


def test_measurement_switches_replay_off(monkeypatch):
    monkeypatch.setattr(config, "LLM_REPLAY", "replay")
    header = start_measurement(["hotel_agent"])
    assert config.LLM_REPLAY == "off"
    assert "LLM replay: off" in header


def test_the_real_recording_still_fits_our_code(monkeypatch):
    # If this fails after adding an agent or changing the mock data, the
    # recording is out of date: record the trip again (ask first, it costs requests).
    monkeypatch.setattr(llm_replay, "RECORDING_FILE", REAL_RECORDING)
    query = json.loads(REAL_RECORDING.read_text(encoding="utf-8"))["user_query"]
    state = run(monkeypatch, "replay", query=query, fake=ForbiddenLLM)

    assert state["trip_constraints"]["budget"] == 300000
    # The real LLM once wrote all wishes as one sentence, and the fake LLM could not show that.
    assert state["trip_constraints"]["needs"] == ["quiet hotel", "near the metro", "good for families"]
    assert [f["total_price"] for f in state["flight_results"]] == [152600, 123400, 157400]
    assert [h["name"] for h in state["hotel_results"]] == [
        "Hôtel Petit Louvre", "Gare du Nord Express Hotel", "Montmartre View Inn",
    ]
    assert all(h["review_ids"] and "PM03" not in h["review_ids"] for h in state["hotel_results"])
    # The real reason was "Highest rating and excellent quietness for families".
    assert state["hotel_results"][0]["unsupported_topics"] == ["family"]
    assert state["hotel_results"][0]["reason"] == ""
    assert state["weather_info"]["city"] == "Paris"
    assert state["budget_analysis"]["within_budget"] is True
    assert [len(day["slots"]) for day in state["itinerary_plan"]] == [3, 3, 3, 0]
    assert state["itinerary_plan"][0]["slots"][0]["place"] == "Eiffel Tower"
    assert state["plan_problems"] == []

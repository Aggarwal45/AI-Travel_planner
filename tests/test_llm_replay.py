# Tests for recording a trip and replaying it without the LLM.

import asyncio
import json
import tempfile
from pathlib import Path

import pytest

from app import config, llm, llm_replay
from app.graph import plan_trip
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


def test_replay_refuses_another_request(monkeypatch):
    run(monkeypatch, "record")
    with pytest.raises(ValueError, match="only works for this request"):
        run(monkeypatch, "replay", query="Plan 4 days in Goa", fake=ForbiddenLLM)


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

    assert state["trip_constraints"]["budget"] == 80000
    assert [f["total_price"] for f in state["flight_results"]] == [31700, 23100, 34700]
    assert [h["name"] for h in state["hotel_results"]] == [
        "Marina Pearl Hotel", "Creekside Budget Inn", "Hotel Sunrise",
    ]
    assert state["weather_info"]["city"] == "Dubai"
    assert state["budget_analysis"]["total"] == 31700 + 20400 + 25067
    assert [len(day["slots"]) for day in state["itinerary_plan"]] == [3, 3, 3, 0]
    assert state["itinerary_plan"][0]["slots"][0]["place"] == "Burj Khalifa"
    # The real LLM wrote "before lunch" for this 14:00 visit again. Our code left it out.
    assert state["itinerary_plan"][0]["slots"][1]["note"] == ""
    assert state["plan_problems"] == []

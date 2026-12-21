# Tests the cost comparison of Phase 8 with the fake LLM: the right model for every agent,
# finished runs are never repeated, and it stops before the daily limit. No real request.

import asyncio
import json
import os

import pytest

from app import config
from eval import measure_routing
from eval.measure_routing import AGENTS, SETUPS, render, run_trips, use_models
from eval.run_eval import BIG, SMALL, read_lines
from tests.fakes import FAKE_TOOLS
from tests.test_run_eval import folder, make_meter  # noqa: F401  (folder is a fixture)


@pytest.fixture(autouse=True)
def put_models_back(monkeypatch):
    for agent in AGENTS:  # use_models changes them, so monkeypatch must know the old values.
        monkeypatch.setenv(f"MODEL_{agent.upper()}", os.getenv(f"MODEL_{agent.upper()}", ""))


def run(folder, monkeypatch, limit=80):  # noqa: F811
    meter = make_meter(folder, limit=limit)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    asyncio.run(run_trips(FAKE_TOOLS, meter, folder, quiet=False))
    return read_lines(folder / "routing_runs.jsonl"), meter


def test_every_agent_gets_its_model():
    use_models(SETUPS["before"])
    assert {config.model_for(agent) for agent in AGENTS} == {BIG}
    use_models(SETUPS["after"])
    assert [agent for agent in AGENTS if config.model_for(agent) == BIG] == ["input_guardrail", "sanitizer"]


def test_both_setups_run_on_the_same_trips_and_never_twice(folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(measure_routing, "TRIPS", 2)
    lines, _ = run(folder, monkeypatch, limit=1000)
    assert [line["key"] for line in lines] == ["before|plan-001", "after|plan-001", "after|plan-002", "before|plan-002"]
    for line in lines:
        used = {call["model"] for call in line["calls"]}
        assert used == ({BIG} if line["setup"] == "before" else {BIG, SMALL})
    again, meter = run(folder, monkeypatch, limit=1000)
    assert again == lines and meter.calls == []


def test_it_stops_before_the_daily_limit(folder, monkeypatch):  # noqa: F811
    lines, meter = run(folder, monkeypatch, limit=17)  # One trip can need 18 on the big model.
    assert lines == [] and meter.log == []


def test_the_report_uses_only_trips_with_both_setups(folder):  # noqa: F811
    def line(setup, case_id, model):
        call = {"model": model, "input_tokens": 1_000_000, "output_tokens": 0}
        return {
            "key": f"{setup}|{case_id}", "setup": setup, "case": {"id": case_id}, "output": {"error": "x"},
            "calls": [call], "requests": 1, "seconds": 2, "commit": "abc", "fingerprint": "123",
        }

    lines = [line("before", "a", BIG), line("after", "a", SMALL), line("before", "b", BIG)]
    (folder / "routing_runs.jsonl").write_text("\n".join(json.dumps(entry) for entry in lines))
    text = render(folder)
    assert "1 of 5 trips" in text and "$0.33000" in text and "$0.17000" in text
    assert "-48% on all 1 trips" in text  # 0.17 instead of 0.33
    assert "Only the 0 trips where both setups delivered a plan: none" in text  # An error is not a saving.

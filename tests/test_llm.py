# Tests for choosing the model per agent, the LLM cache and the measurement header.

import asyncio
import tempfile
from pathlib import Path

import pytest

from app import config, llm, llm_cache
from app.agents.common import Choices
from app.measurement import start_measurement
from tests.fakes import FakeLLM


class CountingLLM(FakeLLM):
    """Remembers which models were really asked."""
    asked = []

    def __init__(self, model):
        self.model = model

    async def ainvoke(self, messages):
        self.asked.append(self.model)
        return await super().ainvoke(messages)


@pytest.fixture
def asked(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", CountingLLM)
    monkeypatch.setattr(CountingLLM, "asked", [])
    # A temporary folder, so fake replies never end up in the real cache.
    with tempfile.TemporaryDirectory() as folder:
        monkeypatch.setattr(llm_cache, "CACHE_FOLDER", Path(folder))
        yield CountingLLM.asked


def ask(agent="hotel_agent", question="Which hotel?"):
    return asyncio.run(llm.ask_llm(agent, Choices, question))


def test_only_the_agent_with_its_own_setting_uses_another_model(monkeypatch, asked):
    monkeypatch.setenv("MODEL_HOTEL_AGENT", "openai/gpt-oss-120b")
    monkeypatch.setenv("MODEL_FLIGHT_AGENT", "")  # empty means: use the default
    ask("hotel_agent")
    ask("flight_agent")
    assert asked == ["openai/gpt-oss-120b", config.LLM_MODEL]


def test_cache_on_asks_the_same_question_only_once(monkeypatch, asked):
    monkeypatch.setattr(config, "LLM_CACHE", True)
    first, first_call = ask()
    second, second_call = ask()
    assert len(asked) == 1
    assert second == first
    assert (first_call["source"], second_call["source"]) == ("llm", "cache")


def test_cache_does_not_mix_up_questions_or_models(monkeypatch, asked):
    monkeypatch.setattr(config, "LLM_CACHE", True)
    ask(question="Which hotel?")
    ask(question="Which flight?")
    monkeypatch.setenv("MODEL_HOTEL_AGENT", "openai/gpt-oss-120b")
    ask(question="Which hotel?")
    assert len(asked) == 3


def test_cache_off_always_asks_again_and_saves_nothing(asked):
    ask()
    ask()
    assert len(asked) == 2
    assert list(llm_cache.CACHE_FOLDER.iterdir()) == []


def test_measurement_switches_the_cache_off_and_records_the_setup(monkeypatch):
    monkeypatch.setattr(config, "LLM_CACHE", True)
    monkeypatch.setenv("MODEL_HOTEL_AGENT", "openai/gpt-oss-120b")
    header = start_measurement(["hotel_agent"])
    assert config.LLM_CACHE is False
    assert "LLM cache: off" in header
    assert "Model of hotel_agent: openai/gpt-oss-120b" in header

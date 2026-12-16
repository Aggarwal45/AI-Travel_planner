# Tests for choosing the model per agent, the LLM cache and the measurement header.

import asyncio
import tempfile
from pathlib import Path

import groq
import httpx
import pytest

from app import config, llm, llm_cache
from app.agents.common import Choices
from app.measurement import start_measurement
from app.summary import render_run_info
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


# --- one retry, only for json_validate_failed ---

def groq_error(code):
    """The same error object that the Groq library raises for a 400 answer."""
    body = {"error": {"message": "Failed", "type": "invalid_request_error", "code": code, "failed_generation": ""}}
    response = httpx.Response(400, json=body, request=httpx.Request("POST", "https://example.com"))
    return groq.BadRequestError("Error code: 400", response=response, body=body)


def fail_first(monkeypatch, *errors):
    """The LLM raises these errors first, then it answers."""
    left = list(errors)

    class FailingLLM(CountingLLM):
        async def ainvoke(self, messages):
            answer = await super().ainvoke(messages)
            if left:
                raise left.pop(0)
            return answer

    monkeypatch.setattr(llm, "get_llm", FailingLLM)


def test_one_retry_after_invalid_json_is_counted_and_shown(monkeypatch, asked):
    fail_first(monkeypatch, groq_error("json_validate_failed"))
    answer, call = ask()
    assert answer.choices
    assert (len(asked), call["retries"]) == (2, 1)
    assert "1 retry after json_validate_failed" in render_run_info({"llm_calls": [call]})


def test_there_is_never_a_second_retry(monkeypatch, asked):
    fail_first(monkeypatch, *[groq_error("json_validate_failed")] * 2)
    with pytest.raises(RuntimeError, match="hotel_agent failed .json_validate_failed"):
        ask()
    assert len(asked) == 2


@pytest.mark.parametrize("error", [
    groq_error("another_code"), groq_error(None), ConnectionError("offline"), ValueError("no body"),
])
def test_other_errors_are_not_retried(monkeypatch, asked, error):
    fail_first(monkeypatch, error)
    with pytest.raises(RuntimeError, match="hotel_agent failed"):
        ask()
    assert len(asked) == 1


def test_the_retry_can_be_switched_off(monkeypatch, asked):
    monkeypatch.setattr(config, "LLM_JSON_RETRIES", 0)
    fail_first(monkeypatch, groq_error("json_validate_failed"))
    with pytest.raises(RuntimeError):
        ask()
    assert len(asked) == 1


def test_no_retry_is_the_normal_case(asked):
    _, call = ask()
    assert (len(asked), call["retries"]) == (1, 0)
    assert "retry" not in render_run_info({"llm_calls": [call]})

# Tests for tokens and cost. They use the real Groq client, but its network is made up.

import asyncio
import json

import httpx
import pytest
from langchain_groq import ChatGroq

from app import llm, tracking
from app.safety.input_guardrail import RequestCheck

BIG, SMALL = "openai/gpt-oss-120b", "openai/gpt-oss-20b"


def call(agent, **more):
    return {
        "agent": agent, "model": BIG, "source": "llm", "seconds": 1.5, "retries": 0,
        "input_tokens": 1000, "output_tokens": 100, "cost_usd": 0.0004, **more,
    }


def groq_with(answers):
    """The real client. Every request gets the next answer instead of going to the internet."""
    waiting = iter(answers)
    network = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(waiting)))
    return lambda model: ChatGroq(model=model, api_key="not-a-real-key", max_retries=0, http_async_client=network)


def good_answer(tokens_in, tokens_out):
    message = {"role": "assistant", "content": json.dumps({"category": "travel"})}
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 1, "model": SMALL,
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out, "total_tokens": tokens_in + tokens_out},
    })


def test_cost_uses_the_price_for_a_million_tokens():
    assert tracking.cost_usd(BIG, 1_000_000, 1_000_000) == pytest.approx(1.04)
    assert tracking.cost_usd(SMALL, 2000, 500) == pytest.approx(0.00052)
    assert tracking.cost_usd("another/model", 5, 5) is None


def test_the_tokens_groq_reports_end_up_in_llm_calls(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", groq_with([good_answer(900, 40)]))
    answer, used = asyncio.run(llm.ask_llm("supervisor", RequestCheck, "a question"))
    assert answer.category == "travel"
    assert (used["input_tokens"], used["output_tokens"], used["source"]) == (900, 40, "llm")
    assert used["cost_usd"] == pytest.approx(tracking.cost_usd(used["model"], 900, 40))


def test_a_retry_counts_as_a_request(monkeypatch):
    broken = httpx.Response(400, json={"error": {"message": "bad", "code": "json_validate_failed"}})
    monkeypatch.setattr(llm, "get_llm", groq_with([broken, good_answer(900, 40)]))
    _, used = asyncio.run(llm.ask_llm("supervisor", RequestCheck, "a question"))
    assert used["retries"] == 1 and tracking.add_up([used])["requests"] == 2


def test_parallel_agents_do_not_mix_their_tokens(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", groq_with([good_answer(100, 1), good_answer(100, 1), good_answer(100, 1)]))

    async def all_at_once():
        return await asyncio.gather(*(llm.ask_llm(name, RequestCheck, name) for name in "abc"))

    assert [used["input_tokens"] for _, used in asyncio.run(all_at_once())] == [100, 100, 100]


def test_add_up_ignores_saved_replies_and_old_trips():
    old = {"agent": "a", "model": BIG, "source": "cache", "seconds": 0, "retries": 0}  # Saved before Phase 8.
    total = tracking.add_up([call("a"), call("b", retries=1), old])
    assert total == {"requests": 3, "input_tokens": 2000, "output_tokens": 200, "seconds": 3.0, "cost_usd": 0.0008}


def test_an_unknown_price_is_never_shown_as_zero():
    calls = [call("a"), call("b", cost_usd=None)]
    assert tracking.add_up(calls)["cost_usd"] is None
    assert "unknown" in tracking.cost_lines(calls)[-2]


def test_the_table_has_one_line_per_agent():
    lines = tracking.cost_lines([call("sanitizer"), call("sanitizer"), call("supervisor")])
    assert [line.split()[0] for line in lines[2:5]] == ["sanitizer", "supervisor", "total"]
    assert lines[2].split()[1:] == ["2", "2000", "200", "3.0", "0.000800"]

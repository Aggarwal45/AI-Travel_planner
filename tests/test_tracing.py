# Tests that traces are off by default and that no private data leaves the computer.
# Nothing is sent: the steps are caught in memory.

import asyncio

import pytest
from langfuse import Langfuse
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import config, llm, measurement, planner, tracing
from app.graph import build_graph
from tests.fakes import FAKE_TOOLS, FakeLLM


def test_tracing_is_off_in_tests():
    assert config.TRACING is False and tracing.trace_settings("trip-1") == {}
    tracing.send_traces()  # Does nothing, and needs no keys.


def test_measurements_switch_tracing_and_the_tool_cache_off(monkeypatch):
    for name in ["LLM_CACHE", "LLM_REPLAY", "TOOL_CACHE", "TRACING"]:
        monkeypatch.setattr(config, name, True)  # monkeypatch puts the old value back later.
    text = measurement.start_measurement([])
    assert not config.TRACING and not config.TOOL_CACHE
    assert "Tracing: off" in text and "Tool cache: off" in text


@pytest.fixture
def sent(monkeypatch):
    """Switch tracing on, but keep every step in memory instead of sending it."""
    memory = InMemorySpanExporter()
    # Langfuse keeps one connection per public key, so every test needs its own key.
    public_key = f"pk-test-{id(memory)}"
    client = Langfuse(
        public_key=public_key, secret_key="sk-test", base_url="http://127.0.0.1:9",
        span_exporter=memory, tracer_provider=TracerProvider(), mask_otel_spans=tracing.clean_spans,
    )
    monkeypatch.setattr(config, "TRACING", True)
    monkeypatch.setattr(config, "LANGFUSE_PUBLIC_KEY", public_key)
    monkeypatch.setattr(tracing, "get_client", lambda: client)
    tracing.get_handler.cache_clear()
    yield memory
    tracing.get_handler.cache_clear()


def test_a_trip_id_that_looks_like_a_phone_number_stays(sent, monkeypatch):
    # Found in the first real trace: the session was called "phase8-check-[removed]".
    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    thread_id = "59619111-5a74-4435-8f09-123456789012"
    asyncio.run(planner.start(build_graph(FAKE_TOOLS, InMemorySaver()), "weather in Dubai", thread_id))
    tracing.send_traces()
    sessions = {step.attributes.get("session.id") for step in sent.get_finished_spans()}
    assert thread_id in sessions and not any("[removed]" in str(name) for name in sessions)


def test_a_trip_shows_every_step_without_private_data(sent, monkeypatch):
    monkeypatch.setenv("SERPAPI_API_KEY", "abcd1234efgh")
    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    request = "Plan 4 days in Dubai. Mail me@example.com or call +971 50 123 4567. Key abcd1234efgh"
    graph = build_graph(FAKE_TOOLS, InMemorySaver())
    trip = asyncio.run(planner.start(graph, request, "trip-1"))
    tracing.send_traces()

    assert trip["review"]  # The trip itself works as before.
    steps = sent.get_finished_spans()
    names = {step.name for step in steps}
    assert {"supervisor", "flight_agent", "hotel_agent", "weather_agent", "validator", "human_review"} <= names
    everything = " ".join(str(dict(step.attributes)) for step in steps)
    assert "Plan 4 days in Dubai" in everything and "trip-1" in everything
    for private in ["me@example.com", "+971 50 123 4567", "abcd1234efgh"]:
        assert private not in everything

# Tests that the graph runs from start to end and fills in the state.
# It uses a fake LLM, so the test is free, fast, needs no key, and always
# gives the same result. It checks our code, not how clever the model is.

from app import graph as graph_module
from app.state import TripConstraints


class FakeLLM:
    """Has the same two methods our node uses, but returns a fixed answer."""

    def with_structured_output(self, schema, **kwargs):
        return self

    def invoke(self, messages):
        return TripConstraints(destination="Dubai", days=4, budget=80000, currency="INR")


def test_graph_fills_trip_constraints(monkeypatch):
    # monkeypatch swaps get_llm for our fake during this test only.
    monkeypatch.setattr(graph_module, "get_llm", lambda: FakeLLM())

    result = graph_module.graph.invoke({"user_query": "Plan 4 days in Dubai, budget 80000 INR"})

    assert result["trip_constraints"] == {
        "destination": "Dubai",
        "days": 4,
        "budget": 80000,
        "currency": "INR",
    }
    # The first node returned only trip_constraints, but user_query is still there.
    assert result["user_query"] == "Plan 4 days in Dubai, budget 80000 INR"

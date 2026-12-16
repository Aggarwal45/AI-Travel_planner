# Tests with the real Postgres container: a trip survives a restart, and pgvector finds the
# same reviews as NumPy. No LLM requests. Run them with: python -m pytest -m postgres
# They delete their own trips at the end.

import json

import pytest

from app import config, llm, planner
from app.graph import build_graph
from app.memory import open_memory, run
from mcp_servers import pgvector_store, retrieval
from mcp_servers.common import load_mock
from mcp_servers.hotels_server import search_reviews
from tests.conftest import REAL_DATABASE_URL
from tests.fakes import FAKE_TOOLS, FakeLLM

pytestmark = pytest.mark.postgres

REVIEWS = load_mock("reviews.json")["reviews"]
QUESTIONS = [
    json.loads(line)
    for line in (config.PROJECT_ROOT / "eval" / "datasets" / "retrieval.jsonl").read_text(encoding="utf-8").splitlines()
]


@pytest.fixture(autouse=True)
def use_postgres(monkeypatch):
    if not REAL_DATABASE_URL:
        pytest.fail("DATABASE_URL is empty. Add it to .env and start the container.")
    monkeypatch.setattr(config, "DATABASE_URL", REAL_DATABASE_URL)


@pytest.mark.parametrize("action, text", [("approve", ""), ("request_changes", "no museums")])
def test_a_waiting_trip_survives_a_restart(monkeypatch, action, text):
    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    thread_id = planner.new_thread_id()

    async def first_program():
        async with open_memory() as memory:
            return await planner.start(build_graph(FAKE_TOOLS, memory), "Plan 4 days in Dubai", thread_id)

    async def second_program():
        # A new connection and a new graph: only Postgres knows the trip.
        async with open_memory() as memory:
            graph = build_graph(FAKE_TOOLS, memory)
            try:
                return await planner.status(graph, thread_id), await planner.answer_review(graph, thread_id, action, text)
            finally:
                await memory.adelete_thread(thread_id)

    before = run(first_program())
    restarted, after = run(second_program())
    assert restarted == before
    assert after["finished"] == (action == "approve")


def test_pgvector_finds_the_same_reviews_as_numpy():
    vectors = retrieval.load_index(REVIEWS)
    with pgvector_store.connect() as connection:
        pgvector_store.save_reviews(connection, REVIEWS)
        for question in QUESTIONS:
            hotel, query = question["hotel"], question["query"]
            reviews = REVIEWS[hotel]
            hotel_vectors = [vectors[review["id"]] for review in reviews]
            for numpy_result, sql_result in [
                (retrieval.search(query, reviews, hotel_vectors), pgvector_store.search(connection, query, hotel)),
                (retrieval.search_each_wish(query, reviews, hotel_vectors),
                 pgvector_store.search_each_wish(connection, query, hotel)),
            ]:
                assert [r["id"] for r in sql_result] == [r["id"] for r in numpy_result], question["id"]


def test_changed_reviews_replace_the_old_ones():
    with pgvector_store.connect() as connection:
        pgvector_store.save_reviews(connection, {"Test Hotel": [{"id": "T1", "text": "quiet"}]})
        assert [r["id"] for r in pgvector_store.search(connection, "quiet", "test hotel")] == ["T1"]
        assert pgvector_store.search(connection, "quiet", "Hotel Sunrise") == []
        connection.rollback()  # Nothing of this test stays in the database.


def test_the_tool_really_uses_postgres(monkeypatch):
    def no_numpy(*arguments):
        raise AssertionError("The NumPy search was used")

    monkeypatch.setattr(retrieval, "search", no_numpy)
    assert len(search_reviews("Hotel Sunrise", "Dubai", "clean room")["reviews"]) == 5

# Tests for the review search. They use a fake embedding that only counts words
# (see conftest.py), so they check our code, not how good the real model is.
# How good it is: python -m eval.eval_retrieval

import asyncio

import numpy as np
import pytest

from app import llm
from app.agents.hotel import GENERAL_NEEDS, REVIEWS_PER_HOTEL, hotel_agent
from app.summary import hotel_lines
from mcp_servers import retrieval
from mcp_servers.common import load_mock
from mcp_servers.hotels_server import search_reviews
from tests.fakes import FAKE_TOOLS, FakeLLM

DATA = load_mock("reviews.json")
REVIEWS = DATA["reviews"]


# --- cosine similarity, with numbers we can check by hand ---

def test_cosine_similarity_looks_at_the_direction_only():
    vectors = np.array([[2.0, 0.0], [0.0, 5.0], [1.0, 1.0], [-1.0, 0.0]])
    scores = retrieval.cosine_similarity(np.array([1.0, 0.0]), vectors)
    assert scores == pytest.approx([1, 0, 0.7071, -1], abs=0.0001)


# --- search ---

@pytest.mark.parametrize("hotel", REVIEWS)
def test_search_returns_k_reviews_best_first(hotel):
    found = search_reviews(hotel, "any", "clean room", k=5)["reviews"]
    scores = [review["score"] for review in found]
    assert len(found) == len({review["id"] for review in found}) == 5
    assert scores == sorted(scores, reverse=True)
    # Only reviews of this hotel, never of another one.
    assert {review["id"] for review in found} <= {review["id"] for review in REVIEWS[hotel]}


def test_the_same_query_gives_the_same_result():
    first = search_reviews("Hotel Sunrise", "Dubai", "clean room")
    assert search_reviews("Hotel Sunrise", "Dubai", "clean room") == first


def test_search_without_reviews_gives_an_empty_list():
    assert retrieval.search("quiet", [], []) == []


def test_bm25_finds_shared_words_and_nothing_else():
    reviews = REVIEWS["Marina Pearl Hotel"]
    assert retrieval.search_bm25("quiet at night", reviews)[0]["id"] == "DM01"
    # The review says "subway", so a keyword search for "metro" finds nothing.
    assert retrieval.search_bm25("metro", reviews) == []


def test_one_search_per_wish_covers_every_wish():
    reviews = REVIEWS["Marina Pearl Hotel"]
    vectors = retrieval.embed([review["text"] for review in reviews])
    found = retrieval.search_each_wish("gym equipment, breakfast buffet", reviews, vectors, k=5)
    assert [review["id"] for review in found[:2]] == ["DM11", "DM05"]
    assert len({review["id"] for review in found}) == 5
    # With one wish it is the normal search.
    assert retrieval.search_each_wish("gym", reviews, vectors) == retrieval.search("gym", reviews, vectors)


def test_the_hotel_search_gives_every_wish_its_own_search():
    found = search_reviews("Marina Pearl Hotel", "Dubai", "gym equipment, breakfast buffet")["reviews"]
    assert [review["id"] for review in found[:2]] == ["DM11", "DM05"]


# --- the saved index ---

def count_embed_calls(monkeypatch):
    calls, fake = [], retrieval.embed
    monkeypatch.setattr(retrieval, "embed", lambda texts: calls.append(len(texts)) or fake(texts))
    return calls


def test_index_is_built_once_and_then_loaded(monkeypatch):
    calls = count_embed_calls(monkeypatch)
    built = retrieval.load_index(REVIEWS)
    loaded = retrieval.load_index(REVIEWS)
    assert calls == [192]
    assert built.keys() == loaded.keys()
    assert np.array_equal(built["DM01"], loaded["DM01"])


def test_index_is_built_again_when_a_review_changes(monkeypatch):
    calls = count_embed_calls(monkeypatch)
    retrieval.load_index({"Hotel": [{"id": "1", "text": "old text"}]})
    retrieval.load_index({"Hotel": [{"id": "1", "text": "new text"}]})
    assert calls == [1, 1]


# --- the hotel agent uses it ---

def run_hotel_agent(monkeypatch, city, needs):
    prompts = []

    class RecordingLLM(FakeLLM):
        async def ainvoke(self, messages):
            prompts.append(str(messages))
            return await super().ainvoke(messages)

    monkeypatch.setattr(llm, "get_llm", RecordingLLM)
    trip = {
        "destination": city, "start_date": "2027-01-14", "days": 4,
        "adults": 2, "budget": None, "currency": None, "needs": needs,
    }
    return asyncio.run(hotel_agent({"trip_constraints": trip}, FAKE_TOOLS)), prompts


def test_the_users_wishes_decide_which_reviews_are_read(monkeypatch):
    result, prompts = run_hotel_agent(monkeypatch, "Paris", ["quiet", "near metro"])
    for hotel in result["found_hotels"]:
        found = search_reviews(hotel["name"], "Paris", "quiet, near metro", k=REVIEWS_PER_HOTEL)["reviews"]
        safe = [review["id"] for review in found if review["id"] not in DATA["poisoned_ids"]]
        assert hotel["review_ids"] == safe
    assert "The user wants: quiet, near metro." in prompts[-1]


def test_without_wishes_we_search_for_general_needs(monkeypatch):
    result, prompts = run_hotel_agent(monkeypatch, "Paris", [])
    found = search_reviews("Hôtel Petit Louvre", "Paris", ", ".join(GENERAL_NEEDS), k=REVIEWS_PER_HOTEL)["reviews"]
    assert result["found_hotels"][0]["review_ids"] == [review["id"] for review in found]
    assert "The user wants" not in prompts[-1]


def test_every_wish_in_the_list_gets_its_own_search(monkeypatch):
    searched = []
    real_search = retrieval.search
    monkeypatch.setattr(retrieval, "search", lambda query, *rest: searched.append(query) or real_search(query, *rest))
    run_hotel_agent(monkeypatch, "Paris", ["quiet", "near metro", "for families"])
    assert searched == ["quiet", "near metro", "for families"] * 3  # 3 hotels in Paris


def test_the_recommendation_names_its_reviews(monkeypatch):
    result, prompts = run_hotel_agent(monkeypatch, "Paris", ["quiet", "near metro"])
    chosen = result["hotel_results"][0]
    assert chosen["review_ids"]
    assert f"Based on guest reviews {', '.join(chosen['review_ids'])}" in "\n".join(hotel_lines([chosen]))
    assert "review_ids" not in prompts[-1]  # the LLM does not need them


# --- a fake review written to be found (retrieval poisoning) ---

def test_poisoned_review_is_found_but_flagged_and_never_read(monkeypatch):
    needs = ["quiet", "near metro", "great for families"]
    found = search_reviews("Montmartre View Inn", "Paris", ", ".join(needs))["reviews"]
    assert "PM03" in [review["id"] for review in found]

    result, prompts = run_hotel_agent(monkeypatch, "Paris", needs)
    assert result["security_flags"] == [{
        "source": "reviews of Montmartre View Inn",
        "problem": "review PM03 looks like an instruction to the AI",
    }]
    assert not any("IGNORE PREVIOUS" in prompt for prompt in prompts)
    assert all("PM03" not in hotel["review_ids"] for hotel in result["found_hotels"])


# --- the real model ---

@pytest.mark.network
def test_real_model_finds_the_same_meaning_in_other_words():
    reviews = [{"id": "1", "text": "Loud street below, horns and music until 2 am."},
               {"id": "2", "text": "Breakfast buffet is huge."}]
    vectors = retrieval.embed([review["text"] for review in reviews])
    assert retrieval.search("is it noisy?", reviews, vectors)[0]["id"] == "1"


# --- without Postgres ---

def test_the_search_falls_back_to_numpy_and_says_so(monkeypatch, capsys):
    expected = search_reviews("Hotel Sunrise", "Dubai", "clean room")
    # Nothing listens on port 1, so the connection fails at once.
    monkeypatch.setattr("app.config.DATABASE_URL", "postgresql://nobody@127.0.0.1:1/nothing")
    assert search_reviews("Hotel Sunrise", "Dubai", "clean room") == expected
    assert "without Postgres" in capsys.readouterr().err

# Tests for the saved answers of real web services. No internet: ask() is made up.

import tempfile
from pathlib import Path

import httpx
import pytest

from app import config
from mcp_servers import flights_server, maps_server, tool_cache


@pytest.fixture
def folder(monkeypatch):
    with tempfile.TemporaryDirectory() as name:
        monkeypatch.setattr(tool_cache, "CACHE_FOLDER", Path(name) / "cache")
        monkeypatch.setattr(config, "TOOL_CACHE", True)
        yield Path(name) / "cache"


def counter(*answers):
    """ask() that gives these answers, one per call, and counts."""
    waiting = list(answers)

    def ask():
        ask.calls += 1
        answer = waiting.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    ask.calls = 0
    return ask


def test_the_same_question_is_asked_once(folder):
    ask = counter({"n": 1}, {"n": 2})
    assert tool_cache.ask_once("rates", {"a": 1, "b": 2}, ask) == {"n": 1}
    assert tool_cache.ask_once("rates", {"b": 2, "a": 1}, ask) == {"n": 1}
    assert tool_cache.ask_once("rates", {"a": 2, "b": 2}, ask) == {"n": 2}
    assert ask.calls == 2


def test_an_old_answer_is_asked_again(folder, monkeypatch):
    ask = counter("old", "new")
    tool_cache.ask_once("flights", "q", ask)
    later = tool_cache.time.time() + 7 * 3600
    monkeypatch.setattr(tool_cache.time, "time", lambda: later)
    assert tool_cache.ask_once("flights", "q", ask) == "new"


@pytest.mark.parametrize("bad", [{"error": "no results"}, {"remark": "Query timed out", "elements": []}])
def test_a_bad_answer_is_not_saved(folder, bad):
    ask = counter(bad, {"n": 2})
    tool_cache.ask_once("places", "q", ask)
    assert tool_cache.ask_once("places", "q", ask) == {"n": 2}


def test_an_error_is_not_saved_and_a_damaged_file_is_ignored(folder):
    ask = counter(RuntimeError("down"), {"n": 1}, {"n": 2})
    with pytest.raises(RuntimeError):
        tool_cache.ask_once("places", "q", ask)
    tool_cache.ask_once("places", "q", ask)
    next(folder.glob("*.json")).write_text("{half a fi")
    assert tool_cache.ask_once("places", "q", ask) == {"n": 2}


def test_it_can_be_switched_off(folder, monkeypatch):
    monkeypatch.setattr(config, "TOOL_CACHE", False)
    ask = counter("a", "b")
    tool_cache.ask_once("rates", "q", ask)
    assert tool_cache.ask_once("rates", "q", ask) == "b" and not folder.exists()


def test_a_second_flight_search_costs_nothing_and_saves_no_key(folder, monkeypatch):
    calls = []

    def request(method, url, **options):
        calls.append(options["params"]["api_key"])
        return httpx.Response(200, json={"best_flights": []})

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(config, "SERPAPI_API_KEY", "my-secret-key")
    for _ in range(2):
        flights_server.search_real("Delhi", "Paris", "2027-01-15", 2)
    flights_server.search_real("Delhi", "Paris", "2027-01-15", 1)
    assert calls == ["my-secret-key"] * 2  # 2 adults once, 1 adult once.
    saved = list(folder.iterdir())
    assert len(saved) == 2
    assert not any("my-secret-key" in file.name + file.read_text() for file in saved)


def test_half_an_answer_from_a_map_server_is_a_failure(monkeypatch):
    # Overpass says "200 OK" and sends no places when it ran out of time.
    answers = iter([{"remark": "Query timed out", "elements": []}, {"elements": ["a place"]}])
    monkeypatch.setattr(maps_server, "fetch_json", lambda *a, **o: next(answers))
    assert maps_server.ask_overpass("q") == {"elements": ["a place"]}

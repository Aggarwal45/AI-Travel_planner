# Tests what happens when a web service fails: try again, but not forever and not for everything.

import asyncio

import httpx
import pytest
from langchain_core.tools import ToolException

from app import llm
from app.agents import common, itinerary
from app.graph import build_graph
from mcp_servers import common as servers
from mcp_servers import maps_server
from mcp_servers.maps_server import travel_time
from tests.fakes import FAKE_TOOLS, FakeLLM


def answer_with(monkeypatch, *answers):
    """Make httpx give these answers, one per call. Returns the list of calls."""
    calls, waiting = [], iter(answers)

    def request(method, url, **options):
        calls.append(url)
        answer = next(waiting)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"ok": True})

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(servers.time, "sleep", lambda seconds: None)
    return calls


@pytest.mark.parametrize("answers", [(503, 200), (httpx.ReadTimeout("slow"), 502, 200)])
def test_a_short_failure_is_tried_again(monkeypatch, answers):
    calls = answer_with(monkeypatch, *answers)
    assert servers.fetch_json("GET", "https://api.example/x") == {"ok": True}
    assert len(calls) == len(answers)


@pytest.mark.parametrize("answers, message", [
    ((503, 503, 503), "error 503"),
    ((httpx.ConnectError("no"),) * 3, "Could not reach api.example"),
])
def test_it_stops_after_two_retries(monkeypatch, answers, message):
    calls = answer_with(monkeypatch, *answers)
    with pytest.raises(RuntimeError, match=message):
        servers.fetch_json("GET", "https://api.example/x?api_key=SECRET")
    assert len(calls) == 3


@pytest.mark.parametrize("code", [400, 401, 429])
def test_errors_that_will_not_go_away_are_not_tried_again(monkeypatch, code):
    calls = answer_with(monkeypatch, code)
    with pytest.raises(RuntimeError, match=str(code)):
        servers.fetch_json("GET", "https://api.example/x")
    assert len(calls) == 1


def test_a_tool_that_hangs_is_stopped(monkeypatch):
    class Hanging:
        async def ainvoke(self, arguments):
            await asyncio.sleep(60)

    monkeypatch.setattr(common, "TOOL_TIMEOUT_SECONDS", 0.05)
    with pytest.raises(ToolException, match="did not answer in time"):
        asyncio.run(common.call_tool({"slow": Hanging()}, [], "slow"))


def test_an_unknown_travel_time_does_not_stop_the_trip():
    class NoRoute:
        async def ainvoke(self, arguments):
            raise ToolException("no route")

    flags = []
    place = {"name": "An island", "latitude": 1.0, "longitude": 2.0}
    assert asyncio.run(itinerary.minutes_between({"travel_time": NoRoute()}, flags, place, place)) is None
    assert flags[0]["problem"] == "no travel time to An island"


def test_travel_time_also_takes_coordinates():
    # A map may not know the name of a real hotel, but we have its coordinates.
    by_name = travel_time("Marina Pearl Hotel", "Burj Khalifa")
    hotel = servers.find_by_name({h["name"]: h for h in servers.load_mock("hotels.json")["hotels"]}, "Marina Pearl Hotel")
    burj = next(a for a in servers.load_mock("maps.json")["cities"]["Dubai"]["attractions"] if a["name"] == "Burj Khalifa")
    by_position = travel_time(itinerary.position(hotel), itinerary.position(burj))
    assert by_position["minutes"] == by_name["minutes"]


def overpass_place(name, languages, **more):
    tags = {"name": name, "tourism": "attraction", **{f"name:x{n}": name for n in range(languages)}}
    return {"tags": tags, "lat": 1.0, "lon": 2.0, **more}


@pytest.fixture
def real_map(monkeypatch):
    """Real mode for the map, with made-up answers. Returns the list of questions."""
    questions = []

    def ask(query):
        questions.append(query)
        museum = {"tags": {"name": "Musee", "name:en": "Museum", "tourism": "museum"}, "center": {"lat": 3.0, "lon": 4.0}}
        return {"elements": [overpass_place("A tree", 0), museum, overpass_place("Tower", 50), overpass_place("Tower", 9)]}

    maps_server.places_near.cache_clear()
    monkeypatch.setattr(maps_server.config, "MOCK_MODE", False)
    monkeypatch.setattr(maps_server, "geocode_real", lambda city: {"latitude": 1.0, "longitude": 2.0})
    monkeypatch.setattr(maps_server, "ask_overpass", ask)
    yield questions
    maps_server.places_near.cache_clear()


def test_famous_places_come_first_and_one_question_is_enough(real_map):
    places = maps_server.find_attractions("Paris", "sightseeing")["attractions"]
    assert [place["name"] for place in places] == ["Tower", "A tree"]
    assert maps_server.find_attractions("Paris", "museum")["attractions"] == [
        {"name": "Museum", "category": "museum", "latitude": 3.0, "longitude": 4.0}
    ]
    assert maps_server.find_attractions("Paris", "beach")["attractions"] == []
    assert len(real_map) == 1


def test_only_the_attractions_can_be_mock_data(real_map, monkeypatch):
    assert maps_server.find_attractions("Paris", "sightseeing")["source"] == "OpenStreetMap"
    monkeypatch.setattr(maps_server.config, "MOCK_ATTRACTIONS", True)
    answer = maps_server.find_attractions("Paris", "sightseeing")
    assert answer["source"] == "mock data" and answer["attractions"][0]["name"] == "Eiffel Tower"
    assert len(real_map) == 1  # Only the first call asked the map.
    # Everything else stays real: travel times still come from the real service.
    monkeypatch.setattr(maps_server, "travel_time_real", lambda start, end, mode: (7.0, 12.0))
    assert maps_server.travel_time("48.85,2.29", "48.87,2.33")["minutes"] == 12


def test_the_next_map_server_is_tried_and_mail_ru_is_the_last(monkeypatch):
    calls = answer_with(monkeypatch, 504, httpx.ReadTimeout("slow"), 200)
    assert maps_server.ask_overpass("a question") == {"ok": True}
    assert calls == maps_server.OVERPASS_URLS
    assert "overpass-api.de" in calls[0] and "kumi" in calls[1] and "mail.ru" in calls[2]


def test_a_broken_map_does_not_stop_the_trip(monkeypatch):
    calls = []

    class Broken:
        async def ainvoke(self, arguments):
            calls.append(arguments)
            raise ToolException("the map is busy")

    monkeypatch.setattr(llm, "get_llm", FakeLLM)
    graph = build_graph({**FAKE_TOOLS, "find_attractions": Broken()})
    result = asyncio.run(graph.ainvoke({"user_query": "Plan 4 days in Dubai, budget 80000 INR"}))
    assert len(calls) == 1  # It does not wait for every category, and it does not plan again.
    assert [p["check"] for p in result["plan_problems"]] == ["map"]
    assert "sightseeing places are missing" in result["final_text"] and len(result["itinerary_plan"]) == 4

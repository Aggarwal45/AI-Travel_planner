# Tests what happens when a web service fails: try again, but not forever and not for everything.

import asyncio

import httpx
import pytest
from langchain_core.tools import ToolException

from app.agents import common, itinerary
from mcp_servers import common as servers
from mcp_servers.maps_server import travel_time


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

# Tests the whole path: the client starts the servers, calls a tool, gets data.
# It is slower than the other tests because it starts real server programs.

import asyncio
import json

from app.mcp_client import get_tools


async def list_and_call():
    tools = {tool.name: tool for tool in await get_tools()}
    answer = await tools["convert"].ainvoke(
        {"amount": 100, "from_currency": "AED", "to_currency": "INR"}
    )
    return tools, answer


def test_client_lists_and_calls_tools():
    # MCP tools are async, so asyncio.run lets this normal test wait for them.
    tools, answer = asyncio.run(list_and_call())

    assert set(tools) == {
        "search_flights",
        "search_hotels", "get_hotel_reviews",
        "get_forecast", "get_climate_average",
        "get_rate", "convert",
        "geocode", "find_attractions", "travel_time",
    }
    # An MCP answer is a list of content blocks. Our data is JSON text in the first.
    assert json.loads(answer[0]["text"])["converted"] == 2506.7

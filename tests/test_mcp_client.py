# Tests the real path: start a server, keep the session open, call its tools.
# It is slower than the other tests because it starts a real server program.
# Only one server, because they all work the same way.

import asyncio

import pytest
from langchain_core.tools import ToolException

from app.agents.common import call_tool
from app.mcp_client import open_tools


async def use_one_session():
    async with open_tools(["currency"]) as tools:
        first = await call_tool(tools, [], "convert", amount=100, from_currency="AED", to_currency="INR")
        second = await call_tool(tools, [], "get_rate", from_currency="AED", to_currency="INR")

        # A failed tool must raise an error, and the session must survive it.
        with pytest.raises(ToolException):
            await call_tool(tools, [], "get_rate", from_currency="XXX", to_currency="INR")
        third = await call_tool(tools, [], "get_rate", from_currency="USD", to_currency="INR")
    return set(tools), first, second, third


def test_one_session_answers_several_calls():
    names, first, second, third = asyncio.run(use_one_session())
    assert names == {"get_rate", "convert", "get_daily_cost"}
    assert first["converted"] == 2506.7
    assert second["rate"] == 25.067
    assert third["rate"] == 92.06

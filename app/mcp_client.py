# Connects to the MCP servers and returns their tools as LangChain tools.
# Agents get their tools from here and never import a server directly, so we
# can replace a server without changing any agent.
# List all tools with: python -m app.mcp_client

import asyncio
import sys
from contextlib import AsyncExitStack, asynccontextmanager

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from app import config

SERVERS = ["flights", "hotels", "weather", "currency", "maps"]


def server_settings(name):
    """How to reach one server."""
    if config.MCP_URL:  # In Docker every server runs in its own container.
        return {"transport": "streamable_http", "url": config.MCP_URL.format(name=name)}
    return {
        # stdio = the client starts the server as a separate program and they
        # talk through its input and output.
        "transport": "stdio",
        "command": sys.executable,  # The Python that is running now (our .venv).
        "args": ["-m", f"mcp_servers.{name}_server"],
        "cwd": str(config.PROJECT_ROOT),
        # A new program does not get our settings automatically, so we pass these.
        "env": {
            "MOCK_MODE": str(config.MOCK_MODE), "MOCK_ATTRACTIONS": str(config.MOCK_ATTRACTIONS),
            "FIXED_TODAY": config.FIXED_TODAY,
            "DATABASE_URL": config.DATABASE_URL, "TOOL_CACHE": str(config.TOOL_CACHE),
        },
    }


@asynccontextmanager
async def open_tools(server_names, settings=None):
    """Start the servers, give their tools as {name: tool}, and stop them at the end.
    settings = another function than server_settings. Only the public demo needs that.

    Use it like this:
        async with open_tools(["flights", "hotels"]) as tools:
            ...
    """
    if config.MCP_URL:
        # Over HTTP every call opens its own connection. Nothing has to start, so it is fast.
        # With one open session, a single failed call broke that tool until the API restarted,
        # also when its server was long back.
        tools = {}
        for name in server_names:
            for tool in await load_mcp_tools(None, connection=server_settings(name), handle_tool_errors=False):
                tools[tool.name] = tool
        yield tools
        return

    # Why we keep the sessions open: by default the adapter starts a new server
    # program for EVERY tool call. That took 2 to 3 seconds per call, while the
    # tool itself needs a few milliseconds. With one open session per server, we
    # pay for the start only once.
    settings = settings or server_settings
    client = MultiServerMCPClient({name: settings(name) for name in server_names})
    tools = {}

    # AsyncExitStack is a pile of open things. When the "async with" block ends,
    # even because of an error, it closes them all, the last one first.
    async with AsyncExitStack() as open_sessions:
        # One after another on purpose. Opening them all at once is faster, but
        # needs harder code: the same task must open and close each session.
        for name in server_names:
            session = await open_sessions.enter_async_context(client.session(name))
            # handle_tool_errors=False: a failed tool raises an error. Otherwise the
            # error text comes back as if it were a normal answer.
            for tool in await load_mcp_tools(session, handle_tool_errors=False):
                tools[tool.name] = tool

        yield tools  # The code inside the caller's "async with" block runs here.


async def print_tools():
    print(f"Mock mode: {config.MOCK_MODE}")
    print("Starting the servers, this takes a few seconds...")
    async with open_tools(SERVERS) as tools:
        for tool in tools.values():
            print(f"  {tool.name}({', '.join(tool.args)})")


if __name__ == "__main__":
    asyncio.run(print_tools())

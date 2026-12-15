# Connects to all MCP servers and returns their tools as LangChain tools.
# Agents get their tools from here and never import a server directly, so we
# can replace a server without changing any agent.
# List all tools with: python -m app.mcp_client

import asyncio
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient

from app import config

SERVERS = ["flights", "hotels", "weather", "currency", "maps"]


def server_settings(name):
    """How to start one server."""
    return {
        # stdio = the client starts the server as a separate program and they
        # talk through its input and output. Phase 10 changes this to HTTP.
        "transport": "stdio",
        "command": sys.executable,  # The Python that is running now (our .venv).
        "args": ["-m", f"mcp_servers.{name}_server"],
        "cwd": str(config.PROJECT_ROOT),
        # A new program does not get our settings automatically, so we pass this one.
        "env": {"MOCK_MODE": str(config.MOCK_MODE)},
    }


async def get_tools():
    """Return the tools of all servers in one list."""
    client = MultiServerMCPClient({name: server_settings(name) for name in SERVERS})
    return await client.get_tools()


async def print_tools():
    print(f"Mock mode: {config.MOCK_MODE}")
    for tool in await get_tools():
        print(f"  {tool.name}({', '.join(tool.args)})")


if __name__ == "__main__":
    asyncio.run(print_tools())

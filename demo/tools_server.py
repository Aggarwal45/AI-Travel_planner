# One tool server with the tools of several servers. Only the public demo uses it: there the
# memory is small (690 MB), and every extra program costs about 47 MB.
# "mock" = all tools with mock data. "real" = the tools of the services that need no key.
# The demo API starts both: python -m demo.tools_server mock

import sys
from importlib import import_module

from mcp.server.fastmcp import FastMCP

from app import config
from mcp_servers.common import run_server

NO_KEY_NEEDED = {
    "weather": ["get_forecast", "get_climate_average"],  # Also finds the city on the real map.
    "currency": ["get_rate", "convert", "get_daily_cost"],
}
TOOLS = {
    "mock": {
        "flights": ["search_flights"],
        "hotels": ["search_hotels", "get_hotel_reviews", "search_reviews"],
        "maps": ["geocode", "find_attractions", "travel_time"],
        **NO_KEY_NEEDED,
    },
    "real": NO_KEY_NEEDED,
}


def server_settings(name):
    """How to start one of the two. app/mcp_client.py calls this."""
    return {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "demo.tools_server", name],
        "cwd": str(config.PROJECT_ROOT),
        # Nothing else, so a tool server never sees a key. The saved answers of the real
        # services contain only cities and currencies, and keep us below their limits.
        "env": {"MOCK_MODE": str(name == "mock"), "TOOL_CACHE": "true", "DATABASE_URL": "", "NOMINATIM_USER_AGENT": ""},
    }


def build_server(name):
    server = FastMCP(f"demo-{name}", log_level="WARNING")
    for part, tools in TOOLS[name].items():
        module = import_module(f"mcp_servers.{part}_server")
        for tool in tools:
            server.add_tool(getattr(module, tool))
    return server


if __name__ == "__main__":
    run_server(build_server(sys.argv[1]))

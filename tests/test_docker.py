# Tests for Phase 10 that need no Docker: the tool servers over HTTP, and the rules in the
# Docker files that keep secrets and the database safe.

import asyncio
import logging
import os
import re
import socket
import subprocess
import sys
import time

import httpx
import pytest
from langchain_core.tools import ToolException

from app import config
from app.agents.common import call_tool
from app.mcp_client import open_tools, server_settings

ROOT = config.PROJECT_ROOT
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

# Starts a real tool server like in Docker, but only for this computer and on a free port.
START = """
import sys
from app import config
from mcp_servers import common, currency_server
config.MCP_HTTP = True
mcp, port = currency_server.mcp, int(sys.argv[1])
run = mcp.run
def run_here(transport):
    mcp.settings.host, mcp.settings.port = "127.0.0.1", port
    mcp.settings.transport_security.allowed_hosts = [f"127.0.0.1:{port}"]
    run(transport=transport)
mcp.run = run_here
common.run_server(mcp)
"""


def start_server(port):
    program = subprocess.Popen(
        [sys.executable, "-c", START, str(port)], cwd=ROOT, env=os.environ,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health").json() == {"status": "ok"}:
                return program
        except httpx.HTTPError:
            time.sleep(0.5)
    program.kill()
    raise AssertionError("The server did not start")


def stop_server(program):
    program.terminate()
    program.wait()


@pytest.fixture
def port(monkeypatch):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        number = free.getsockname()[1]
    monkeypatch.setattr(config, "MCP_URL", f"http://127.0.0.1:{number}/mcp")
    return number


def test_a_tool_works_again_after_its_server_was_gone(port):
    """One failed call once broke the tool until the API restarted."""
    async def convert(tools):
        return await call_tool(tools, [], "convert", amount=100, from_currency="AED", to_currency="INR")

    async def story():
        server = start_server(port)
        try:
            async with open_tools(["currency"]) as tools:
                assert (await convert(tools))["converted"] == 2506.7
                with pytest.raises(ToolException, match="XXX"):  # An error of the tool itself.
                    await call_tool(tools, [], "get_rate", from_currency="XXX", to_currency="INR")

                stop_server(server)
                with pytest.raises(ToolException, match="cannot be reached"):
                    await convert(tools)

                server = start_server(port)
                assert (await convert(tools))["converted"] == 2506.7
        finally:
            stop_server(server)

    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    asyncio.run(story())


def test_a_stopped_server_without_docker_gives_a_clear_error(monkeypatch):
    """It was an unknown error once: the API answered 500, and the page said that the API is not running."""
    monkeypatch.setattr(config, "MCP_URL", "")
    # A server that stops by itself at its first call.
    broken = "import os; from mcp_servers import currency_server as s; s.config.MOCK_MODE = True; " \
             "s.load_mock = lambda name: os._exit(1); s.mcp.run()"
    settings = {**server_settings("currency"), "args": ["-c", broken]}
    monkeypatch.setattr("app.mcp_client.server_settings", lambda name: settings)

    async def story():
        async with open_tools(["currency"]) as tools:
            for _ in range(2):  # The first call and the later ones fail in different ways.
                with pytest.raises(ToolException, match="cannot be reached"):
                    await call_tool(tools, [], "get_rate", from_currency="AED", to_currency="INR")

    asyncio.run(story())


def test_a_server_refuses_calls_with_another_name(port):
    server = start_server(port)
    try:
        answer = httpx.post(f"http://127.0.0.1:{port}/mcp", headers={"Host": "evil.example"}, json={})
        assert answer.status_code == 421
    finally:
        stop_server(server)


def test_every_server_gets_its_own_address(monkeypatch):
    monkeypatch.setattr(config, "MCP_URL", "http://mcp-{name}:8000/mcp")
    assert server_settings("maps") == {"transport": "streamable_http", "url": "http://mcp-maps:8000/mcp"}
    monkeypatch.setattr(config, "MCP_URL", "")
    assert server_settings("maps")["transport"] == "stdio"


def service(name):
    """The text of one service in docker-compose.yml."""
    return re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S)", COMPOSE, re.DOTALL | re.MULTILINE).group(1)


def test_every_container_gets_only_its_own_keys():
    keys = {name: set(re.findall(r"^\s+(\w*(?:KEY|PASSWORD|DATABASE_URL)\w*):", service(name), re.MULTILINE)) for name in [
        "ui", "mcp-flights", "mcp-hotels", "mcp-weather", "mcp-currency", "mcp-maps",
    ]}
    assert keys == {
        "ui": set(), "mcp-weather": set(), "mcp-currency": set(),
        "mcp-flights": {"SERPAPI_API_KEY"}, "mcp-maps": {"ORS_API_KEY"},
        "mcp-hotels": {"SERPAPI_API_KEY", "TAVILY_API_KEY", "DATABASE_URL"},
    }
    assert "env_file" not in COMPOSE  # That would give all keys to a container.


def test_every_open_port_is_only_for_this_computer():
    ports = re.findall(r"^    ports: \[(.*)\]", COMPOSE, re.MULTILINE)
    assert len(ports) == 2 and all(port.startswith('"127.0.0.1:') for port in ports)
    assert "ports:" not in service("postgres")


def test_env_never_gets_into_an_image():
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]
    assert rules[0] == "*" and not any(".env" in rule for rule in rules[1:])
    for file in (ROOT / "docker").glob("*.Dockerfile"):
        text = file.read_text(encoding="utf-8")
        assert "USER " in text and "COPY . " not in text


def test_the_tool_server_image_has_everything_the_settings_need():
    # config.py imports visitor.py. Without that file every tool server would stop at the start.
    needed = re.findall(r"^from app\.(\w+) import", (ROOT / "app" / "config.py").read_text(encoding="utf-8"), re.MULTILINE)
    dockerfile = (ROOT / "docker" / "mcp.Dockerfile").read_text(encoding="utf-8")
    assert needed and all(f"app/{name}.py" in dockerfile for name in needed)

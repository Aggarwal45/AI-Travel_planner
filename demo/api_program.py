# Starts the API of the public demo (demo/demo_api.py) as a second program, without any keys.
# Streamlit Cloud runs one page and no containers, so the page must start the API itself.

import atexit
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
# Downloads the embedding model and saves the review vectors.
PREPARE = "from mcp_servers import common, retrieval; retrieval.load_index(common.load_mock('reviews.json')['reviews'])"
SECRET = ("_KEY", "_PASSWORD", "_TOKEN", "_SECRET", "DATABASE_URL")


def demo_settings(port):
    """The settings of the API: the ones from .env.example, where every key is empty.
    An empty setting also wins over a .env file, so the keys of the owner can't get in."""
    system = {name: "" if name.upper().endswith(SECRET) else value for name, value in os.environ.items()}
    return {
        **system, **dotenv_values(ROOT / ".env.example"),
        "MOCK_MODE": "true", "LLM_REPLAY": "replay", "LLM_CACHE": "false", "TRACING": "false",
        # LangChain has its own tracing. It would save the trips of the visitors.
        "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
        "MCP_URL": "", "API_HOST": "127.0.0.1", "API_PORT": str(port),
    }


def free_port():
    # Never port 8000: your normal API with real keys could run there.
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


def ask_health(url):
    """None = no answer (yet)."""
    try:
        return httpx.get(f"{url}/health", timeout=5).json()
    except httpx.HTTPError:
        return None


def start_api():
    """Returns (program, address) when the API answers."""
    port = free_port()
    settings = demo_settings(port)
    # Now, so the first visitor does not wait for it later. If it fails, the first plan tries again.
    subprocess.run([sys.executable, "-c", PREPARE], cwd=ROOT, env=settings)

    program = subprocess.Popen([sys.executable, "-m", "demo.demo_api"], cwd=ROOT, env=settings)
    atexit.register(program.terminate)  # The API stops together with the page.
    url = f"http://127.0.0.1:{port}"
    for _ in range(180):
        health = ask_health(url)
        if health is None:
            time.sleep(1)
            continue
        if health["llm_replay"] == "replay" and health["mock_mode"]:
            return program, url
        break
    program.terminate()
    raise RuntimeError("The API of the demo did not start, or it has the wrong settings.")


def is_broken(program, url):
    """True if the API or one of its tool servers has stopped, e.g. because the memory was full.
    A slow answer is not enough: a restart deletes the trips of all visitors."""
    return program.poll() is not None or (ask_health(url) or {}).get("status") == "broken"


def stop_api(program):
    """Also stops its tool servers. We wait for it, because two APIs need too much memory."""
    program.terminate()
    try:
        program.wait(timeout=20)
    except subprocess.TimeoutExpired:
        program.kill()
        program.wait()

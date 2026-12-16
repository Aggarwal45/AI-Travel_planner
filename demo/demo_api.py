# The API of the public demo. It has the same addresses as app/api.py and uses its code.
# Without a key it plays the recorded trip. With the Groq key of a visitor it plans real trips,
# and only that key is used, only during that one request.
# demo/api_program.py starts it. It has no database: every session has its own memory.

import logging
import re
import time
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from langchain_core.tools import ToolException
from langgraph.checkpoint.memory import InMemorySaver

from app import config, planner
from app.agents.common import ServerGone
from app.api import PlanRequest, ReviewAnswer, problem, run_step
from app.graph import build_graph
from app.mcp_client import open_tools
from app.safety.patterns import is_suspicious
from app.visitor import use_key
from demo.tools_server import server_settings
from mcp_servers.common import load_mock

log = logging.getLogger("uvicorn.error")

MAX_TRIPS = 3  # Per session. A change plans again, so it counts too.
MAX_SESSIONS = 50  # All trips are in memory, and the memory is small.
KEEP_SECONDS = 60 * 60  # A session that nobody used for this long is deleted.
KEY_FORM = re.compile(r"gsk_[A-Za-z0-9]{20,200}")

CITIES = list(load_mock("maps.json")["cities"])
ONLY_THESE = f"The live demo has sample flights and hotels only for {', '.join(CITIES)}. Please choose one of these."
LIVE_NOTE = (
    "MOCK DATA: flights, hotels, guest reviews and sightseeing places are sample data, and travel times are "
    "estimates. Nothing can be booked. Real: the answers of the AI, the weather and the exchange rates."
)


@dataclass
class Session:
    memory: InMemorySaver = field(default_factory=InMemorySaver)
    trips: int = 0
    last_used: float = 0


sessions = {}


def get_session(session_id):
    """The session of this visitor. Old ones are deleted here, so we need no clean-up program."""
    now = time.monotonic()
    for old in [key for key, session in sessions.items() if now - session.last_used > KEEP_SECONDS]:
        del sessions[old]
    if session_id not in sessions and len(sessions) >= MAX_SESSIONS:
        del sessions[min(sessions, key=lambda key: sessions[key].last_used)]
    session = sessions.setdefault(session_id, Session())
    session.last_used = now
    return session


@asynccontextmanager
async def lifespan(app):
    async with open_tools(["mock"], server_settings) as mock, open_tools(["real"], server_settings) as real:
        app.state.mock_tools = mock
        app.state.live_tools = {**mock, **real}  # The real tools replace the mock ones with the same name.
        app.state.broken = False
        yield
        sessions.clear()


app = FastAPI(title="Travel Planner: public demo", lifespan=lifespan)

# Random and long, made by the page. Whoever knows it can read the trips of the session.
SessionId = Annotated[str, Header(alias="X-Session", min_length=32, max_length=64)]
# A header and not a part of the body: an error message about a wrong body repeats the body.
GroqKey = Annotated[str, Header(alias="X-Groq-Key")]


def check_input(key, text, thread_id):
    if key and not KEY_FORM.fullmatch(key):
        raise problem(401, "This does not look like a Groq API key. It starts with gsk_.", thread_id)
    if KEY_FORM.search(text):
        # The text of a request is saved with the trip and sent to the AI.
        raise problem(400, "Your text contains an API key. Please remove it, and delete that key at Groq.", thread_id)


def count_trip(session, thread_id):
    if session.trips >= MAX_TRIPS:
        raise problem(403, f"This session has used its {MAX_TRIPS} live trips. The recorded demo still works.", thread_id)
    session.trips += 1


def watch(step):
    """Two errors of the tools mean something special in this demo."""
    async def watched(graph, *arguments):
        try:
            return await step(graph, *arguments)
        except ServerGone:
            app.state.broken = True  # Our own program stopped. The page sees it at /health and restarts us.
            raise
        except ToolException as error:
            if "No mock data" in str(error):
                raise ValueError(ONLY_THESE) from None
            raise
    return watched


async def run_for_visitor(session, key, thread_id, step, *arguments):
    """Run one step with the memory and the key of this visitor."""
    graph = build_graph(app.state.live_tools if key else app.state.mock_tools, session.memory)
    with use_key(key) if key else nullcontext():
        trip = await run_step(graph, thread_id, watch(step), *arguments)
    if key and trip["status"] in ("waiting_for_review", "finished"):
        trip["mock_note"] = LIVE_NOTE
        trip["text"] = f"{LIVE_NOTE}\n\n{trip['text']}"
    return trip


async def run_counted(session, key, thread_id, step, *arguments):
    """The same for a step that plans. Only live trips are counted."""
    if not key:
        return await run_for_visitor(session, key, thread_id, step, *arguments)
    count_trip(session, thread_id)
    try:
        trip = await run_for_visitor(session, key, thread_id, step, *arguments)
    except HTTPException as error:
        if error.status_code in (401, 409):
            session.trips -= 1  # A typo in the key or a double click must not cost a trip.
        raise
    return {**trip, "trips_left": MAX_TRIPS - session.trips}


@app.get("/health")
async def health():
    return {
        "status": "broken" if app.state.broken else "ok",
        "mock_mode": config.MOCK_MODE, "llm_replay": config.LLM_REPLAY,
    }


@app.post("/plan")
async def plan(body: PlanRequest, session_id: SessionId, key: GroqKey = ""):
    thread_id = planner.new_thread_id()
    check_input(key, body.request, thread_id)
    # Before the first request to the AI, because it uses the free limit of the visitor.
    # An attack goes on to the input guardrail, which explains why it refuses.
    knows_city = any(city.lower() in body.request.lower() for city in CITIES)
    if key and not knows_city and not is_suspicious(body.request):
        raise problem(400, ONLY_THESE, thread_id)
    return await run_counted(get_session(session_id), key, thread_id, planner.start, body.request, thread_id)


@app.post("/plan/{thread_id}/review")
async def review_plan(thread_id: str, body: ReviewAnswer, session_id: SessionId, key: GroqKey = ""):
    check_input(key, body.feedback, thread_id)
    run = run_counted if body.action == "request_changes" and body.feedback.strip() else run_for_visitor
    return await run(get_session(session_id), key, thread_id, planner.answer_review, thread_id, body.action, body.feedback)


@app.post("/plan/{thread_id}/continue")
async def continue_plan(thread_id: str, session_id: SessionId, key: GroqKey = ""):
    """Not counted: the trip was counted when it started."""
    check_input(key, "", thread_id)
    return await run_for_visitor(get_session(session_id), key, thread_id, planner.carry_on, thread_id)


if __name__ == "__main__":
    uvicorn.run(app, host=config.API_HOST, port=config.API_PORT)

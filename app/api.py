# The planner as a web API. The web page (ui/streamlit_app.py) only talks to this file.
# It owns no planning logic: app/planner.py does the work, this file translates it to HTTP.
# Start it with: python -m app.api      Try it at: http://127.0.0.1:8000/docs

import logging
from contextlib import asynccontextmanager
from typing import Literal

import psycopg
import uvicorn
from fastapi import FastAPI, HTTPException
from langchain_core.tools import ToolException
from pydantic import BaseModel, Field

from app import config, planner
from app.graph import SERVERS_NEEDED, build_graph
from app.llm import KeyRefused, LimitReached
from app.mcp_client import open_tools
from app.memory import open_memory, run
from app.safety.output_guardrail import clean_data
from app.tracing import send_traces
from app.tracking import add_up

log = logging.getLogger("uvicorn.error")

# Trips that are being planned right now. Two clicks on "Approve" must not run a trip twice.
busy = set()


@asynccontextmanager
async def lifespan(app):
    """Runs once at the start (until yield) and once at the end. So all requests share the tools."""
    async with open_memory() as memory, open_tools(SERVERS_NEEDED) as tools:
        app.state.graph = build_graph(tools, memory)
        yield
        send_traces()


app = FastAPI(title="Safe Multi-Agent Travel Planner", lifespan=lifespan)


class PlanRequest(BaseModel):
    request: str = Field(min_length=1, max_length=2000, examples=["Plan 4 days in Dubai, budget 80000 INR"])


class ReviewAnswer(BaseModel):
    action: Literal["approve", "request_changes"]
    feedback: str = Field(default="", max_length=2000)


def status_of(trip):
    if trip["state"].get("blocked_reason") and trip["finished"]:
        return "blocked"
    if trip["review"]:
        return "waiting_for_review"
    return "finished" if trip["finished"] else "stopped"


def view(trip):
    """What the outside world may see of a trip. Not the whole state: that also holds raw data."""
    state, review = trip["state"], trip["review"]
    used = add_up(state.get("llm_calls", []))
    has_plan = status_of(trip) in ("waiting_for_review", "finished")
    shown = clean_data({
        "status": status_of(trip),
        "text": review["plan"] if review else state.get("final_text", ""),
        "refused": review["refused"] if review else None,
        # Only the first ones: the plan and its price use these.
        "flight": state.get("flight_results", [])[:1] if has_plan else [],
        "hotel": state.get("hotel_results", [])[:1] if has_plan else [],
        "budget": state.get("budget_analysis") if has_plan else None,
        "itinerary": state.get("itinerary_plan") if has_plan else None,
        "mock_attractions": has_plan and state.get("mock_attractions", False),
        "problems": [problem["message"] for problem in state.get("plan_problems", [])],
        "security_flags": state.get("security_flags", []),
        "wanted_changes": state.get("wanted_changes", []),
        "llm_requests": used["requests"],
        "llm_tokens": used["input_tokens"] + used["output_tokens"],
        "llm_cost_usd": used["cost_usd"],
    })
    # Not cleaned: a random id can look like a phone number.
    return {"thread_id": trip["thread_id"], **shown}


def reason_for_400(error):
    """A short reason that is safe to log and to show: one line, no keys, links or addresses."""
    if type(error) is not ValueError:
        # A library's own kind of ValueError. Its text can contain raw data, so we only name it.
        return f"Something in this trip had an unexpected form ({type(error).__name__})."
    return clean_data(config.hide_secrets(" ".join(str(error).split())))[:400]


def problem(status_code, message, thread_id):
    return HTTPException(status_code, detail={"message": message, "thread_id": thread_id})


async def run_step(graph, thread_id, step, *arguments):
    """Run one step of a trip and turn every expected error into a clear answer."""
    if thread_id in busy:
        raise problem(409, "This trip is still being planned. Please wait.", thread_id)
    busy.add(thread_id)
    try:
        return view(await step(graph, *arguments))
    except planner.TripNotFound as error:
        raise problem(404, str(error), thread_id) from error
    except ValueError as error:  # Our own messages, e.g. "I could not find a destination".
        reason = reason_for_400(error)
        log.warning("400 for trip %s: %s", thread_id, reason)
        raise problem(400, reason, thread_id) from error
    except KeyRefused as error:
        raise problem(401, str(error), thread_id) from error
    except LimitReached as error:
        raise problem(
            429, "The limit of the AI provider is reached. Your progress is saved. Please wait a minute and "
            "try again. If it happens again, the limit of the day may be used up.", thread_id
        ) from error
    except (RuntimeError, ToolException, psycopg.Error) as error:
        # The details go to our log, not to the user: they can contain addresses of services.
        log.error("Trip %s stopped: %s", thread_id, config.hide_secrets(str(error)))
        raise problem(
            503, "A service did not answer. Your progress is saved, so please try again in a minute.", thread_id
        ) from error
    finally:
        busy.discard(thread_id)


@app.get("/health")
async def health():
    """Docker and the cloud host ask this to see if the app is alive."""
    return {
        "status": "ok", "mock_mode": config.MOCK_MODE, "llm_replay": config.LLM_REPLAY,
        "memory": "postgres" if config.DATABASE_URL else "only while the program runs",
    }


@app.post("/plan")
async def plan(body: PlanRequest):
    """Plan a trip. The answer comes when the plan waits for the review."""
    thread_id = planner.new_thread_id()
    return await run_step(app.state.graph, thread_id, planner.start, body.request, thread_id)


@app.get("/plan/{thread_id}")
async def get_plan(thread_id: str):
    """Read a saved trip. It changes nothing and needs no LLM."""
    try:
        return view(await planner.status(app.state.graph, thread_id))
    except planner.TripNotFound as error:
        raise problem(404, str(error), thread_id) from error


@app.post("/plan/{thread_id}/review")
async def review_plan(thread_id: str, body: ReviewAnswer):
    """Approve the plan, or ask for a change and get a new plan."""
    return await run_step(app.state.graph, thread_id, planner.answer_review, thread_id, body.action, body.feedback)


@app.post("/plan/{thread_id}/continue")
async def continue_plan(thread_id: str):
    """Go on with a trip that stopped because a service failed. Finished steps are not repeated."""
    return await run_step(app.state.graph, thread_id, planner.carry_on, thread_id)


if __name__ == "__main__":
    # Not "uvicorn app.api:app": on Windows, Postgres needs the event loop from run().
    run(uvicorn.Server(uvicorn.Config(app, host=config.API_HOST, port=config.API_PORT)).serve())

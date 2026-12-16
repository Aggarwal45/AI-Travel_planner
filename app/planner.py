# Starts a trip, sends the user's answer to a waiting trip, and continues an interrupted one.
# The command line (app/cli.py) uses these functions, and the API in Phase 7 will too.
# Every trip has a thread_id. The memory keeps one state per thread_id.

from uuid import uuid4

from langgraph.types import Command

from app.llm_replay import replay_mode, start_trip
from app.tracing import trace_settings


class TripNotFound(ValueError):
    """The API answers this one with 404, and other wrong input with 400."""


def settings(thread_id):
    return {"configurable": {"thread_id": thread_id}}


def run_settings(thread_id):
    """For running the graph. Reading a state needs no trace."""
    return {**settings(thread_id), **trace_settings(thread_id)}


async def status(graph, thread_id):
    """Where is this trip? review = the plan to show if it waits for the user, otherwise None."""
    saved = await graph.aget_state(settings(thread_id))
    if not saved.values:
        raise TripNotFound(f"There is no trip with the id {thread_id}.")
    return {
        "thread_id": thread_id,
        "state": saved.values,
        "review": saved.interrupts[0].value if saved.interrupts else None,
        "finished": not saved.next,  # next = the nodes that still have to run.
    }


def new_thread_id():
    # Random and long: whoever knows the id can read the trip, so it must not be easy to guess.
    return str(uuid4())


async def start(graph, user_query, thread_id):
    """Plan a trip until the graph waits for the user, or is finished."""
    start_trip(user_query)
    await graph.ainvoke({"user_query": user_query}, run_settings(thread_id))
    return await status(graph, thread_id)


async def answer_review(graph, thread_id, action, feedback=""):
    """Send the user's answer to a trip that waits for it."""
    if action not in ("approve", "request_changes"):
        raise ValueError("The action must be approve or request_changes.")
    if action == "request_changes" and not feedback.strip():
        raise ValueError("Please say what you want to change.")
    # Without this check, a second "approve" would start something that is already finished.
    if (await status(graph, thread_id))["review"] is None:
        raise ValueError("This trip is not waiting for a review.")
    # Checked before the graph goes on: otherwise the trip stops halfway and can't be approved any more.
    if action == "request_changes" and replay_mode() == "replay":
        raise ValueError("A recording has no answer to a change. You can only approve this plan.")

    # Command(resume=...) becomes the return value of interrupt() in app/human_review.py.
    answer = {"action": action, "feedback": feedback.strip()}
    await graph.ainvoke(Command(resume=answer), run_settings(thread_id))
    return await status(graph, thread_id)


async def carry_on(graph, thread_id):
    """Continue a trip that stopped because of an error. Finished nodes do not run again."""
    now = await status(graph, thread_id)
    if now["finished"] or now["review"]:
        return now
    if replay_mode() == "replay":
        start_trip(now["state"]["user_query"], now["state"].get("llm_calls", []))
    await graph.ainvoke(None, run_settings(thread_id))  # None = no new input, use the saved state.
    return await status(graph, thread_id)

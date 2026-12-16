# Records the LLM replies of one real trip, and plays them back with 0 requests.
# LLM_REPLAY in .env: record = save the replies, replay = use them, off = neither.
# Unlike the cache, a recording still works tomorrow: the cache needs exactly the
# same prompt, and some prompts contain today's date.

import json
import re
from contextvars import ContextVar
from datetime import date

from app import config
from app.visitor import visitor_key

RECORDING_FILE = config.PROJECT_ROOT / "recordings" / "trip.json"

# The trip we are recording or replaying now. With a normal variable, two visitors at the same
# moment took replies from each other. A ContextVar has its own value for every request to the
# API, and all agents of one trip still see the same dictionary.
current_trip = ContextVar("current_trip")


def replay_mode():
    """A visitor with an own key gets real answers. Everybody else gets what LLM_REPLAY says."""
    return "off" if visitor_key() else config.LLM_REPLAY


def words(text):
    # Copying a request easily adds a space, a line break or a quote mark, or loses the last dot.
    # That does not change the trip. Another city, number or wish does.
    return re.findall(r"\w+", text.lower())


def start_trip(user_query, finished_calls=()):
    """Call this before every trip. finished_calls = the llm_calls of a trip that goes on after an error."""
    trip = {}
    current_trip.set(trip)
    if replay_mode() == "record":
        trip.update(user_query=user_query, recorded_on=str(date.today()), replies={})

    if replay_mode() == "replay":
        if not RECORDING_FILE.exists():
            raise ValueError("There is no recording yet. Run one trip with LLM_REPLAY=record first.")
        trip.update(json.loads(RECORDING_FILE.read_text(encoding="utf-8")))
        # The replies contain option numbers. "Option 2" for Dubai would point to
        # a different hotel in Goa, so a recording only fits its own request.
        if words(trip["user_query"]) != words(user_query):
            raise ValueError(
                "Replay mode knows only one request, and yours has other words. "
                f'The recording only works for this request: "{trip["user_query"]}"'
            )
        for call in finished_calls:  # These replies are used already.
            del trip["replies"].get(call["agent"], [])[:1]


def record_reply(agent, model, reply):
    # One list per agent: parallel agents finish in a different order every time,
    # but the calls of one agent always keep their order.
    replies = current_trip.get({}).setdefault("replies", {})
    replies.setdefault(agent, []).append({"model": model, "reply": reply.model_dump()})


def next_reply(agent, schema):
    """Return (reply, model) for the next recorded call of this agent."""
    replies = current_trip.get({}).get("replies", {}).get(agent)
    if not replies:
        raise ValueError(f"The recording has no reply left for {agent}. Record the trip again.")
    saved = replies.pop(0)
    return schema.model_validate(saved["reply"]), saved["model"]


def finish_trip():
    """Call this after a trip that worked. A failed trip never replaces a good recording."""
    if replay_mode() == "record":
        RECORDING_FILE.parent.mkdir(exist_ok=True)
        RECORDING_FILE.write_text(json.dumps(current_trip.get(), indent=2, ensure_ascii=False), encoding="utf-8")

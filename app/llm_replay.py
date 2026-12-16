# Records the LLM replies of one real trip, and plays them back with 0 requests.
# LLM_REPLAY in .env: record = save the replies, replay = use them, off = neither.
# Unlike the cache, a recording still works tomorrow: the cache needs exactly the
# same prompt, and some prompts contain today's date.

import json
import re
from datetime import date

from app import config

RECORDING_FILE = config.PROJECT_ROOT / "recordings" / "trip.json"

# The trip we are recording or replaying now.
trip = {}


def words(text):
    # Copying a request easily adds a space, a line break or a quote mark, or loses the last dot.
    # That does not change the trip. Another city, number or wish does.
    return re.findall(r"\w+", text.lower())


def start_trip(user_query):
    """Call this before every trip."""
    trip.clear()
    if config.LLM_REPLAY == "record":
        trip.update(user_query=user_query, recorded_on=str(date.today()), replies={})

    if config.LLM_REPLAY == "replay":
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


def record_reply(agent, model, reply):
    # One list per agent: parallel agents finish in a different order every time,
    # but the calls of one agent always keep their order.
    trip["replies"].setdefault(agent, []).append({"model": model, "reply": reply.model_dump()})


def next_reply(agent, schema):
    """Return (reply, model) for the next recorded call of this agent."""
    # trip is empty if the program restarted after the trip began.
    replies = trip.get("replies", {}).get(agent)
    if not replies:
        raise ValueError(f"The recording has no reply left for {agent}. Record the trip again.")
    saved = replies.pop(0)
    return schema.model_validate(saved["reply"]), saved["model"]


def finish_trip():
    """Call this after a trip that worked. A failed trip never replaces a good recording."""
    if config.LLM_REPLAY == "record":
        RECORDING_FILE.parent.mkdir(exist_ok=True)
        RECORDING_FILE.write_text(json.dumps(trip, indent=2, ensure_ascii=False), encoding="utf-8")

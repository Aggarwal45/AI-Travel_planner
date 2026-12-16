# Sends every step of a trip to Langfuse, so we can see later which agent did what.
# It works like a flight recorder: nodes, tools and LLM calls with time and tokens.
# It is on when the Langfuse keys are in .env. Tests and measurements switch it off.

import re
from functools import cache

from app import config
from app.safety.output_guardrail import PERSONAL_DATA, REMOVED

# The name Langfuse uses for our trip id.
SESSION_ID = "session.id"


def without_private_data(text):
    """Langfuse is a service on the internet, so keys and contact data must not go there."""
    text = config.hide_secrets(text)
    for pattern in PERSONAL_DATA.values():
        text = re.sub(pattern, REMOVED, text)
    return text


def clean_spans(*, params):
    """Langfuse calls this just before it sends a group of steps (spans).

    We clean here, at the last moment, because then everything is plain text. Nothing
    can slip through inside an object. If this function fails, Langfuse sends nothing.
    """
    # Imported here: without tracing, the app does not need to load Langfuse (about 1 second).
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for span_id, span in params.spans.items():
        # Not the trip id: a random id can look like a phone number, and then the steps of
        # this trip would land in the wrong session.
        texts = {
            name: value for name, value in span.attributes.items() if isinstance(value, str) and name != SESSION_ID
        }
        changed = {name: without_private_data(value) for name, value in texts.items()}
        changed = {name: value for name, value in changed.items() if value != texts[name]}
        if changed:
            patches[span_id] = OtelSpanPatch(set_attributes=changed)
    return MaskOtelSpansResult(span_patches=patches)


@cache  # One connection for the whole program.
def get_client():
    from langfuse import Langfuse

    return Langfuse(
        public_key=config.LANGFUSE_PUBLIC_KEY,
        secret_key=config.LANGFUSE_SECRET_KEY,
        base_url=config.LANGFUSE_BASE_URL,
        # So you can filter in Langfuse: trips with mock data say nothing about real ones.
        environment="mock" if config.MOCK_MODE else "real",
        mask_otel_spans=clean_spans,
    )


@cache  # The same handler for all trips: it remembers which trip waits for a review.
def get_handler():
    from langfuse.langchain import CallbackHandler

    get_client()  # The handler uses this client, with our cleaning.
    return CallbackHandler(public_key=config.LANGFUSE_PUBLIC_KEY)


def trace_settings(thread_id=None):
    """Add this to the config of graph.ainvoke(). Empty when tracing is off."""
    if not config.TRACING:
        return {}
    settings = {"callbacks": [get_handler()], "run_name": "travel planner"}
    if thread_id:
        # A session groups the first plan and all its changes.
        settings["metadata"] = {"langfuse_session_id": thread_id}
    return settings


def send_traces():
    """Langfuse sends in the background. Call this before the program ends, or steps get lost."""
    if config.TRACING:
        get_client().flush()

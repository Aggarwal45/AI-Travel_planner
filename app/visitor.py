# The Groq key of a visitor of the public demo ("bring your own key").
# A ContextVar has its own value for every request to the API, so visitors never share a key.
# The key is only here, and only while one request of this visitor runs. It is never part of
# the trip's state, so it cannot get into a saved trip.

from contextlib import contextmanager
from contextvars import ContextVar

# None, or {"key": the key, "models": the chat models built with it}
current_visitor = ContextVar("current_visitor", default=None)


@contextmanager
def use_key(key):
    """Everything inside the "with" block uses this key, and nothing afterwards."""
    before = current_visitor.set({"key": key, "models": {}})
    try:
        yield
    finally:
        current_visitor.get().clear()  # Also for a task that still holds the dictionary.
        current_visitor.reset(before)


def visitor_key():
    visitor = current_visitor.get()
    return visitor.get("key", "") if visitor else ""

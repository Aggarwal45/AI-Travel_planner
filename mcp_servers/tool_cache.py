# Saves the answers of the real web services on disk for a while.
# Free plans are small (SerpApi: 250 searches a month) and the map servers are often down.
# A saved answer costs nothing and is there at once. Mock mode does not need this.

import hashlib
import json
import time

from app import config

CACHE_FOLDER = config.PROJECT_ROOT / ".tool_cache"

# How long an answer stays good, in hours. Prices change fast, streets do not.
KEEP_HOURS = {
    "flights": 6, "hotels": 6, "forecast": 3, "rates": 12,
    "reviews": 7 * 24, "climate": 30 * 24, "places": 30 * 24, "travel_time": 30 * 24,
}


def cache_file(kind, question):
    """One file per question. The name is a fingerprint, so it shows nothing about the question."""
    fingerprint = hashlib.sha256(json.dumps(question, sort_keys=True).encode()).hexdigest()
    return CACHE_FOLDER / f"{kind}_{fingerprint[:32]}.json"


def is_complete(answer):
    # SerpApi and Overpass can say "200 OK" and still report a problem in one of these fields.
    return not (isinstance(answer, dict) and ("error" in answer or "remark" in answer))


def ask_once(kind, question, ask):
    """Return the saved answer if it is fresh enough. Otherwise call ask() and save its answer.

    question must contain everything that changes the answer, and never a key.
    """
    if not config.TOOL_CACHE:
        return ask()

    file = cache_file(kind, question)
    try:
        saved = json.loads(file.read_text(encoding="utf-8"))
        if time.time() - saved["saved_at"] < KEEP_HOURS[kind] * 3600:
            return saved["answer"]
    except (OSError, ValueError, KeyError):
        pass  # Nothing saved yet, or the file is damaged. Then we simply ask.

    answer = ask()  # An error is raised here and never saved.
    if is_complete(answer):
        CACHE_FOLDER.mkdir(exist_ok=True)
        # First another file, then rename: a second program never reads half an answer.
        unfinished = file.with_suffix(".tmp")
        unfinished.write_text(json.dumps({"saved_at": time.time(), "answer": answer}), encoding="utf-8")
        unfinished.replace(file)
    return answer

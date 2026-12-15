# Saves LLM replies on disk, so asking the same question again while we develop
# does not use up our free daily requests. Switch it on with LLM_CACHE=true in .env.
# Never use it for timing or attack measurements: it repeats ONE old reply, and
# those measurements need a fresh reply every time.

import hashlib
import json

from app import config

CACHE_FOLDER = config.PROJECT_ROOT / ".llm_cache"


def cache_file(model, schema, messages):
    """Return the file for this exact question. Any change gives another file."""
    question = json.dumps([model, schema.model_json_schema(), messages])
    # A prompt is too long for a file name. A hash is a short fingerprint of it.
    fingerprint = hashlib.sha256(question.encode()).hexdigest()
    return CACHE_FOLDER / f"{fingerprint}.json"


def load_reply(model, schema, messages):
    """Return the saved reply, or None if we never asked this question."""
    file = cache_file(model, schema, messages)
    if not file.exists():
        return None
    return schema.model_validate_json(file.read_text(encoding="utf-8"))


def save_reply(model, schema, messages, reply):
    CACHE_FOLDER.mkdir(exist_ok=True)
    cache_file(model, schema, messages).write_text(reply.model_dump_json(), encoding="utf-8")

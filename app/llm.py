# Creates the chat model and sends questions to it.
# Agents call ask_llm() and never name a provider or model themselves,
# so we can change the model in .env without touching any agent code.

import time
from functools import cache

from langchain.chat_models import init_chat_model
from langchain_core.callbacks import get_usage_metadata_callback

from app import config
from app.llm_cache import load_reply, save_reply
from app.llm_replay import next_reply, record_reply, replay_mode
from app.tracking import cost_usd
from app.visitor import current_visitor, visitor_key


class KeyRefused(RuntimeError):
    """The provider does not accept the API key."""


class LimitReached(RuntimeError):
    """Too many requests or tokens for the plan of this key."""


def build_llm(model, key):
    return init_chat_model(
        model,
        model_provider=config.LLM_PROVIDER,
        api_key=key,
        # 0 = least random. We want facts pulled out, not creative writing.
        temperature=0,
        max_retries=config.LLM_MAX_RETRIES,
    )


# @cache: the first call builds the model, later calls get the same one back.
# (This keeps the connection, not the replies. Replies are in llm_cache.py.)
# Building it takes about half a second, and nothing else can run meanwhile,
# so building one per agent would slow down the parallel step.
@cache
def our_llm(model):
    if not config.LLM_API_KEY:
        raise ValueError("LLM_API_KEY is missing. Add it to your .env file.")
    return build_llm(model, config.LLM_API_KEY)


def get_llm(model):
    """Return the chat model with this name."""
    if not visitor_key():
        return our_llm(model)
    # Never with @cache: that would keep the key of a visitor in memory after the trip.
    models = current_visitor.get()["models"]
    if model not in models:
        models[model] = build_llm(model, visitor_key())
    return models[model]


class InvalidJsonError(RuntimeError):
    """The provider could not turn the LLM's answer into JSON. Asking again may help."""


def is_invalid_json(error):
    """True only for Groq's error json_validate_failed, not for other bad requests."""
    body = getattr(error, "body", None)
    details = body.get("error") if isinstance(body, dict) else None
    return isinstance(details, dict) and details.get("code") == "json_validate_failed"


async def send_to_llm(agent, model, schema, messages):
    """Make one real request. Returns (answer, seconds)."""
    # strict=True makes the provider follow the shape exactly, so we get a Python
    # object back instead of free text we must decode.
    llm = get_llm(model).with_structured_output(schema, method="json_schema", strict=True)

    started = time.perf_counter()
    try:
        answer = await llm.ainvoke(messages)
    except Exception as error:
        if is_invalid_json(error):
            raise InvalidJsonError(f"The LLM call of {agent} failed (json_validate_failed).") from error
        status = getattr(error, "status_code", None)
        if status in (401, 403):
            raise KeyRefused("The AI provider did not accept the API key.") from error
        if status == 429:
            raise LimitReached("The limit of the AI provider is reached.") from error
        # Each provider has its own error types, so we turn them all into one
        # clear message. "from error" keeps the original for debugging.
        raise RuntimeError(f"The LLM call of {agent} failed ({type(error).__name__}).") from error
    return answer, round(time.perf_counter() - started, 2)


async def send_with_retry(agent, model, schema, messages):
    """Returns (answer, seconds, retries). Asks again only after json_validate_failed.

    Strict JSON should never fail, but with gpt-oss on Groq it sometimes does, and
    without a retry one such error ends the whole trip.
    """
    started = time.perf_counter()
    retries = 0
    while True:
        try:
            answer, _ = await send_to_llm(agent, model, schema, messages)
            return answer, round(time.perf_counter() - started, 2), retries
        except InvalidJsonError:
            if retries >= config.LLM_JSON_RETRIES:
                raise
            retries += 1


def describe_call(agent, model, source, seconds=0, retries=0, input_tokens=0, output_tokens=0):
    """One entry of llm_calls. Only source "llm" was a real request."""
    return {
        "agent": agent, "model": model, "source": source, "seconds": seconds, "retries": retries,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cost_usd": cost_usd(model, input_tokens, output_tokens),
    }


async def ask_llm(agent, schema, messages):
    """Get an answer in the shape of schema. Returns (answer, llm_call).

    We look in the cheapest place first: the recording, the cache, then the real LLM.
    """
    model = config.model_for(agent)

    if replay_mode() == "replay":
        answer, model = next_reply(agent, schema)
        return answer, describe_call(agent, model, "recording")

    # The cache is a folder on disk. The answers for a visitor are private, so they are not saved.
    use_cache = config.LLM_CACHE and not visitor_key()
    answer = load_reply(model, schema, messages) if use_cache else None
    if answer:
        llm_call = describe_call(agent, model, "cache")
    else:
        # LangChain adds up the tokens of every answer inside this block. A request that fails
        # with json_validate_failed reports no tokens, so after a retry the number is too low.
        with get_usage_metadata_callback() as usage:
            answer, seconds, retries = await send_with_retry(agent, model, schema, messages)
        used = usage.usage_metadata.values()  # One entry per model.
        llm_call = describe_call(
            agent, model, "llm", seconds, retries,
            sum(entry["input_tokens"] for entry in used), sum(entry["output_tokens"] for entry in used),
        )
        if use_cache:
            save_reply(model, schema, messages, answer)

    if replay_mode() == "record":
        record_reply(agent, model, answer)
    return answer, llm_call

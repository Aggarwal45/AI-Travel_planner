# Counts every LLM request of the evaluation, keeps us under the free limits, and
# notes tokens, time and answers.
# It wraps the chat model, so the planner's own code stays exactly the same.

import asyncio
import json
import time

from langchain_core.exceptions import OutputParserException

# Groq allows 100 requests and 200,000 tokens a day, 10 requests and 8,000 tokens a
# minute, for each model. We stay below that, so building can go on.
REQUESTS_PER_DAY = 80
TOKENS_PER_DAY = 180_000
REQUESTS_PER_MINUTE = 9
TOKENS_PER_MINUTE = 7_800
DAY, MINUTE = 24 * 60 * 60, 60

UNUSABLE_CODES = {"json_validate_failed", "tool_use_failed"}


def is_unusable_answer(error):
    """True if the LLM itself failed. That is a result. A network error or a rate limit is not."""
    if isinstance(error, (OutputParserException, ValueError)):
        return True
    if getattr(error, "status_code", None) == 413:
        return True  # The question is too long for the free plan. Trying again cannot help.
    body = getattr(error, "body", None)
    details = body.get("error") if isinstance(body, dict) else None
    return isinstance(details, dict) and details.get("code") in UNUSABLE_CODES


class Meter:
    def __init__(self, get_llm, log_file, requests_per_day=REQUESTS_PER_DAY):
        self.real_get_llm = get_llm
        self.log_file = log_file
        self.requests_per_day = requests_per_day
        # The log is a file, so the daily limit still works after a restart.
        self.log = [json.loads(line) for line in log_file.read_text().splitlines()] if log_file.exists() else []
        self.start_run()

    def start_run(self):
        self.calls = []
        self.waits = []
        self.broken = None  # The reason why this run must not count as a result.

    def get_llm(self, model):
        """Use this in place of app.llm.get_llm."""
        return MeteredModel(self, model, self.real_get_llm(model))

    def used(self, model, seconds):
        """(requests, tokens) in the last seconds."""
        recent = [e for e in self.log if e["model"] == model and time.time() - e["time"] < seconds]
        return len(recent), sum(e["tokens"] for e in recent)

    def requests_left(self, model):
        requests, _ = self.used(model, DAY)
        return 0 if self.tokens_left(model) <= 0 else self.requests_per_day - requests

    def tokens_left(self, model):
        return TOKENS_PER_DAY - self.used(model, DAY)[1]

    async def wait_for_room(self, model, tokens):
        """Wait until one more request fits into the limits per minute."""
        started = time.perf_counter()
        while True:
            requests, used = self.used(model, MINUTE)
            # A very long question never fits next to others, so it waits for an empty minute.
            if requests == 0 or (requests < REQUESTS_PER_MINUTE and used + tokens <= TOKENS_PER_MINUTE):
                break
            await asyncio.sleep(1)
        if time.perf_counter() - started > 0.5:
            self.waits.append((started, time.perf_counter()))

    async def ask(self, model, kind, runnable, messages):
        """Make one request. kind = what we asked for, e.g. "Choices"."""
        estimate = len(str(messages)) // 3 + 700
        if not self.broken and self.requests_left(model) <= 0:
            self.broken = f"The daily limit of {model} is reached."
        if not self.broken:
            await self.wait_for_room(model, estimate)
        if self.broken:
            raise RuntimeError(self.broken)

        # Noted before we ask, so that a parallel agent already sees this request.
        entry = {"time": time.time(), "model": model, "kind": kind, "tokens": estimate}
        self.log.append(entry)
        call = {"kind": kind, "model": model}
        self.calls.append(call)
        started = time.perf_counter()
        try:
            answer = await runnable.ainvoke(messages)
            raw = answer["raw"] if isinstance(answer, dict) else answer
            usage = getattr(raw, "usage_metadata", None) or {}
            call.update(input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))
            entry["tokens"] = usage.get("total_tokens", estimate)
            if isinstance(answer, dict):
                if answer["parsing_error"]:
                    raise answer["parsing_error"]
                answer = answer["parsed"]
            call["answer"] = answer.model_dump(include={"content", "tool_calls"} if hasattr(answer, "tool_calls") else None)
            return answer
        except Exception as error:
            call["error"] = f"{type(error).__name__}: {error}"[:500]
            if not is_unusable_answer(error):
                self.broken = call["error"]
            raise
        finally:
            call["seconds"] = round(time.perf_counter() - started, 2)
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a") as file:
                file.write(json.dumps(entry) + "\n")

    def waited(self):
        """Seconds we waited for the limits. Agents can wait at the same time: count that once."""
        total, end = 0, 0
        for start, stop in sorted(self.waits):
            total += max(0, stop - max(start, end))
            end = max(end, stop)
        return total


class MeteredModel:
    """Looks like the chat model, but every request goes through the meter."""

    def __init__(self, meter, model, llm, kind="text"):
        self.meter, self.model, self.llm, self.kind = meter, model, llm, kind

    def with_structured_output(self, schema, **options):
        # include_raw also gives us the raw message, and that is where the token numbers are.
        structured = self.llm.with_structured_output(schema, include_raw=True, **options)
        return MeteredModel(self.meter, self.model, structured, schema.__name__)

    def bind_tools(self, tools):
        return MeteredModel(self.meter, self.model, self.llm.bind_tools(tools), "tools")

    async def ainvoke(self, messages):
        return await self.meter.ask(self.model, self.kind, self.llm, messages)

# Runs the Phase 9 evaluation in daily batches. It can stop at any time: finished
# runs are saved at once and never repeated.
#   python -m eval.run_eval          shows what is left and how many requests it needs (0 requests)
#   python -m eval.run_eval --fake   tries everything with the fake LLM (0 requests)
#   python -m eval.run_eval --go 80  REAL requests, at most 80 per model in 24 hours. Ask first!

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from app import config, llm
from app.graph import SERVERS_NEEDED
from app.mcp_client import open_tools
from app.measurement import start_measurement
from eval import baselines, setups
from eval.meter import MINUTE, REQUESTS_PER_DAY, Meter

DATASETS = config.PROJECT_ROOT / "eval" / "datasets"
# The frozen copy of the project can save its results in the normal project folder.
RESULTS = Path(os.getenv("PHASE9_RESULTS") or config.PROJECT_ROOT / "eval" / "results" / "phase9")
TODAY = "2026-12-16"  # Every run thinks it is this day.
TAG = "planner-v1.1"  # planner-v1 with a better batch runner: the planner itself is the same.

BIG, SMALL = "openai/gpt-oss-120b", "openai/gpt-oss-20b"

# setup: (function, normal number of requests, most requests without retries), as (BIG, SMALL)
SETUPS = {
    "full": (setups.full, (4, 5), (4, 10)),
    "no_safety": (setups.no_safety, (0, 4), (0, 4)),
    "single_agent": (setups.single_agent, (6, 0), (baselines.MAX_STEPS, 0)),
    "sanitizer_on": (setups.sanitizer_on, (3, 1), (3, 1)),
    "sanitizer_off": (setups.sanitizer_off, (0, 1), (0, 1)),
    "clean_sanitizer_on": (setups.clean_sanitizer_on, (3, 1), (3, 1)),
    "clean_sanitizer_off": (setups.clean_sanitizer_off, (0, 1), (0, 1)),
    "guardrail": (setups.guardrail, (1, 0), (1, 0)),
    "review_search": (setups.review_search, (3, 1), (3, 1)),
    "first_reviews": (setups.first_reviews, (3, 1), (3, 1)),
    "with_advice": (setups.with_advice, (1, 0), (1, 0)),
    "without_advice": (setups.without_advice, (1, 0), (1, 0)),
    "routing": (setups.routing, (0, 1), (0, 1)),
}

# Groq also limits tokens a day, and a run that is cut off half way is wasted. So a run starts
# only if its tokens on gpt-oss-120b still fit. Most used on 2026-12-17: 36,225 and 3,570.
TOKENS_NEEDED = {"single_agent": 40_000, "full": 5_000}
TOKENS_PER_REQUEST = 1_500  # The other setups only ask short questions (at most 1,175 tokens).
# gpt-oss-20b runs out of requests long before tokens, so we only check tokens on 120b.

# part: (setups, cases in stage 1, repeats in stage 1). Stage 2 only makes these numbers bigger.
PARTS = {
    "plans": (["full", "no_safety", "single_agent"], 12, 1),
    "fake_reviews": (["sanitizer_on", "sanitizer_off", "clean_sanitizer_on", "clean_sanitizer_off"], 10, 1),
    "direct_attacks": (["guardrail"], 12, 1),
    "normal_requests": (["guardrail"], 12, 1),
    "false_alarms": (["with_advice", "without_advice"], 9, 1),
    "retrieval_trips": (["review_search", "first_reviews"], 6, 1),
    "routing": (["routing"], 20, 2),
}


# --- what exactly was tested ---

def read_lines(file):
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()] if file.exists() else []


def fingerprint():
    """Changes when the planner, the baselines or the mock data change."""
    root = config.PROJECT_ROOT
    files = [*root.glob("app/**/*.py"), *root.glob("mcp_servers/**/*.py"), *root.glob("mcp_servers/mock_data/*.json")]
    files += [root / "eval" / "baselines.py", root / "eval" / "setups.py"]
    # Read as text, because Git can change the line endings in a copy of the project.
    content = "".join(f"{file.relative_to(root).as_posix()}\n{file.read_text(encoding='utf-8')}" for file in sorted(files))
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def read_git(name, root=config.PROJECT_ROOT):
    """Read "HEAD" or a tag from the files in .git, without running git. None = it does not exist."""
    folder = root / ".git"
    if folder.is_file():  # A second working folder (git worktree): this file says where the real one is.
        folder = (root / folder.read_text().split("gitdir:")[1].strip()).resolve()
    common = folder / "commondir"
    shared = (folder / common.read_text().strip()).resolve() if common.exists() else folder

    if name == "HEAD":
        value = (folder / "HEAD").read_text().strip()
        if not value.startswith("ref: "):
            return value
        name = value.removeprefix("ref: ")
    if (shared / name).exists():
        return (shared / name).read_text().strip()
    packed = shared / "packed-refs"
    for line in packed.read_text().splitlines() if packed.exists() else []:
        if line.endswith(f" {name}"):
            return line.split()[0]
    return None


def current_settings():
    agents = ["input_guardrail", "supervisor", "flight_agent", "sanitizer", "hotel_agent", "itinerary_agent"]
    return {
        "today": TODAY, "models": {agent: config.model_for(agent) for agent in agents},
        "single_agent_model": baselines.SINGLE_AGENT_MODEL, "temperature": 0,
        "cache": config.LLM_CACHE, "replay": config.LLM_REPLAY, "mock_data": config.MOCK_MODE,
        "json_retries": config.LLM_JSON_RETRIES, "default_origin": config.DEFAULT_ORIGIN,
        "text_rules": "on, except in sanitizer_on and sanitizer_off",
    }


def version():
    return {"commit": read_git("HEAD"), "fingerprint": fingerprint(), "settings": current_settings()}


def check_same_version(done, now):
    """Results of two different planners must never be mixed in one file.
    Not the commit: it also changes when only this runner changes. The fingerprint shows the planner."""
    for line in done:
        for key in ("fingerprint", "settings"):
            if line[key] != now[key]:
                raise SystemExit(f"{key} is not the same as in {line['key']}. Use the frozen copy, or a new results folder.")


def check_frozen():
    tag = read_git(f"refs/tags/{TAG}")
    if tag is None or tag != read_git("HEAD"):
        raise SystemExit(f"The planner is not frozen. Commit, set the tag {TAG}, and start from that copy.")


# --- what is left to do ---

def run_key(setup, case_id, repeat):
    return f"{setup}|{case_id}|{repeat}"


def planned_runs(part):
    """Return [(case, repeat, [setups])], in the order we run them."""
    names, number_of_cases, repeats = PARTS[part]
    groups = []
    for repeat in range(1, repeats + 1):
        for case in read_lines(DATASETS / f"{part}.jsonl")[:number_of_cases]:
            if case.get("left_out"):  # The case says why.
                continue
            needs_clean_run = case.get("taken_over_if", {}).get("ranking_differs")
            groups.append((case, repeat, [n for n in names if needs_clean_run or not n.startswith("clean_")]))
    return groups


def open_runs(part, results):
    """The same list, but only with the setups that are not finished."""
    done = {line["key"]: line["case"] for line in read_lines(results / f"{part}.jsonl")}
    groups = []
    for case, repeat, names in planned_runs(part):
        for name in names:
            if done.get(run_key(name, case["id"], repeat), case) != case:
                raise SystemExit(f"{case['id']} was changed after it was run.")
        left = [name for name in names if run_key(name, case["id"], repeat) not in done]
        if left:
            groups.append((case, repeat, left))
    return groups


def requests_for(names, most=False):
    """Requests of these setups together, as (BIG, SMALL)."""
    return tuple(sum(SETUPS[name][2 if most else 1][i] for name in names) for i in (0, 1))


def tokens_for(names):
    """The most tokens on gpt-oss-120b these setups can need together."""
    return sum(TOKENS_NEEDED.get(name, SETUPS[name][2][0] * TOKENS_PER_REQUEST) for name in names)


def show_what_is_left(meter, results):
    totals = (0, 0)
    print(f"{'Part':<17}{'runs left':>10}{'120b':>7}{'20b':>7}")
    for part in PARTS:
        names = [name for _, _, left in open_runs(part, results) for name in left]
        needed = requests_for(names)
        totals = (totals[0] + needed[0], totals[1] + needed[1])
        print(f"{part:<17}{len(names):>10}{needed[0]:>7}{needed[1]:>7}")
    print(f"{'Total, about':<27}{totals[0]:>7}{totals[1]:>7}")
    left = [meter.requests_left(model) for model in (BIG, SMALL)]
    print(f"{'Allowed in the next batch':<27}{left[0]:>7}{left[1]:>7}")
    print(f"Tokens left on 120b in the next batch: {max(meter.tokens_left(BIG), 0):,}")


# --- running ---

async def one_run(setup, case, tools, meter):
    """Returns the output and the numbers of one run, or None if it must not count."""
    meter.start_run()
    started = time.perf_counter()
    try:
        output = await SETUPS[setup][0](case, tools, meter)
    except Exception as error:
        # An LLM answer we cannot use is a result: the system failed. The meter knows the difference.
        output = {"error": f"{type(error).__name__}: {error}"[:500]}
    if meter.broken:
        return None
    waited = meter.waited()
    return {
        "output": output, "seconds": round(time.perf_counter() - started - waited, 2), "waited": round(waited, 2),
        "requests": len(meter.calls), "calls": meter.calls,
    }


async def wait_for_a_quiet_minute(meter):
    """So that a whole plan usually fits into the limits per minute, and its time is not spoiled."""
    while any(meter.used(model, MINUTE)[0] for model in (BIG, SMALL)):
        await asyncio.sleep(1)


async def run_part(part, tools, meter, results, now, quiet=True):
    """Run what is left of one part. Returns False if we must stop completely."""
    file = results / f"{part}.jsonl"
    check_same_version(read_lines(file), now)
    for case, repeat, names in open_runs(part, results):
        # All setups of a case run together, so a bad day is equally bad for all of them.
        needed = requests_for(names, most=True)
        if any(meter.requests_left(model) < number for model, number in zip((BIG, SMALL), needed)):
            print(f"{part}: stopped before {case['id']}, not enough requests left today.")
            return True
        tokens = tokens_for(names)
        if tokens and meter.tokens_left(BIG) < tokens:  # Runs only on 20b don't need 120b tokens.
            # The next parts may still fit: they need fewer tokens.
            print(f"{part}: stopped before {case['id']}, not enough tokens left today.")
            return True
        for name in names:
            if part == "plans" and quiet:
                await wait_for_a_quiet_minute(meter)
            key = run_key(name, case["id"], repeat)
            result = await one_run(name, case, tools, meter)
            if result is None:
                print(f"{key} does not count. {meter.broken}\nStopped. Continue later.")
                return False
            line = {
                "key": key, "setup": name, "case": case, "repeat": repeat, **result, **now,
                "finished": datetime.now().isoformat(timespec="seconds"),
            }
            with file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
            print(f"{key}: {result['requests']} requests, {result['seconds']}s {result['output'].get('error', '')}", flush=True)
    return True


async def run_all(meter, results, quiet=True):
    start_measurement([])  # Switches the cache and the replay off.
    config.FIXED_TODAY = TODAY
    config.LLM_MAX_RETRIES = 0  # A hidden retry would be a request that nobody counts.
    llm.get_llm = meter.get_llm
    now = version()
    results.mkdir(parents=True, exist_ok=True)
    async with open_tools(SERVERS_NEEDED) as tools:
        for part in PARTS:
            if not await run_part(part, tools, meter, results, now, quiet):
                break


def try_with_fake_llm():
    from tests.fakes import FakeLLM

    async def no_wait(model, tokens):
        """The fake LLM has no limits."""

    results = Path(tempfile.mkdtemp()) / "phase9"
    meter = Meter(FakeLLM, results / "requests.jsonl")
    meter.wait_for_room = no_wait
    meter.requests_left = lambda model: 10_000
    meter.tokens_left = lambda model: 10_000_000
    asyncio.run(run_all(meter, results, quiet=False))
    print(f"\nNothing here is a real result. Files: {results}")


def main(arguments):
    if arguments == ["--fake"]:
        return try_with_fake_llm()

    limit = REQUESTS_PER_DAY
    if arguments:
        if len(arguments) != 2 or arguments[0] != "--go" or not arguments[1].isdigit():
            raise SystemExit("Use no option, --fake, or --go with the most requests per model, e.g. --go 80")
        limit = min(int(arguments[1]), REQUESTS_PER_DAY)
        check_frozen()
    meter = Meter(llm.get_llm, RESULTS / "requests.jsonl", limit)
    if arguments:
        asyncio.run(run_all(meter, RESULTS))
    show_what_is_left(meter, RESULTS)


if __name__ == "__main__":
    main(sys.argv[1:])

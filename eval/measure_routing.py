# Phase 8: what does model routing save? Plans the first 5 trips of the Phase 9 test cases twice:
# "before" = the big model for every agent, "after" = the small model for the easier jobs.
#   python -m eval.measure_routing          shows the results so far (0 requests)
#   python -m eval.measure_routing --fake   tries everything with the fake LLM (0 requests)
#   python -m eval.measure_routing --go 80  REAL requests, at most 80 per model in 24 hours. Ask first!

import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from statistics import median

from app import config, llm
from app.graph import SERVERS_NEEDED
from app.mcp_client import open_tools
from app.measurement import start_measurement
from app.tracking import cost_usd
from eval import meter as limits
from eval.report import plan_checks, table, tokens
from eval.run_eval import BIG, DATASETS, SMALL, TODAY, fingerprint, one_run, read_git, read_lines, wait_for_a_quiet_minute
from eval.scoring import passed

RESULTS = config.PROJECT_ROOT / "eval" / "results" / "phase8"
TRIPS = 5  # The first 5, not chosen by hand, so we cannot pick trips that look good.

AGENTS = ["input_guardrail", "supervisor", "flight_agent", "sanitizer", "hotel_agent", "itinerary_agent"]
SETUPS = {
    "before": {agent: BIG for agent in AGENTS},
    # The two safety jobs keep the big model. This is what .env.example uses.
    "after": {agent: BIG if agent in ("input_guardrail", "sanitizer") else SMALL for agent in AGENTS},
}
# The most requests of one run without retries, as (BIG, SMALL): plan-003 needed 14 in Phase 9.
MOST_REQUESTS = {"before": (14, 0), "after": (4, 10)}
# The most tokens on the big model. In Phase 9, plan-003 used 16,647 on both models together.
MOST_TOKENS = {"before": 25_000, "after": 5_000}


def use_models(models):
    """config.model_for reads these names before every call, so no agent has to change."""
    for agent, model in models.items():
        os.environ[f"MODEL_{agent.upper()}"] = model


def order(number):
    """Every second trip starts with the other setup, so a slow hour does not hit only one of them."""
    return ["before", "after"] if number % 2 == 0 else ["after", "before"]


def fits(meter, names):
    needed = [sum(MOST_REQUESTS[name][i] for name in names) for i in (0, 1)]
    return (
        all(meter.requests_left(model) >= number for model, number in zip((BIG, SMALL), needed))
        and meter.tokens_left(BIG) >= sum(MOST_TOKENS[name] for name in names)
    )


async def run_trips(tools, meter, results, quiet=True):
    """Run what is left. Finished runs are saved at once and never repeated."""
    file = results / "routing_runs.jsonl"
    planner = fingerprint()
    done = read_lines(file)
    if any(line["fingerprint"] != planner for line in done):
        raise SystemExit("The planner changed since the first runs. Use a new results folder.")
    finished = {line["key"] for line in done}
    for number, case in enumerate(read_lines(DATASETS / "plans.jsonl")[:TRIPS]):
        left = [name for name in order(number) if f"{name}|{case['id']}" not in finished]
        if left and not fits(meter, left):
            print(f"Stopped before {case['id']}, not enough requests or tokens left today.")
            return
        for name in left:
            if quiet:
                await wait_for_a_quiet_minute(meter)
            use_models(SETUPS[name])
            result = await one_run("full", case, tools, meter)
            if result is None:
                print(f"{name}|{case['id']} does not count. {meter.broken}\nStopped. Continue later.")
                return
            line = {
                "key": f"{name}|{case['id']}", "setup": name, "case": case, **result, "models": SETUPS[name],
                "commit": read_git("HEAD"), "fingerprint": planner,
                "finished": datetime.now().isoformat(timespec="seconds"),
            }
            with file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
            print(f"{line['key']}: {result['requests']} requests, {result['seconds']}s {result['output'].get('error', '')}", flush=True)


# --- the report ---

def cost(line):
    return sum(cost_usd(c["model"], c.get("input_tokens") or 0, c.get("output_tokens") or 0) for c in line["calls"])


def requests_on(line, model):
    return sum(call["model"] == model for call in line["calls"])


def saving(runs, case_ids):
    """How much cheaper "after" is, in percent."""
    price = {name: sum(cost(runs[name][case_id]) for case_id in case_ids) for name in SETUPS}
    return f"{(price['after'] / price['before'] - 1) * 100:+.0f}%"


def render(results):
    lines = read_lines(results / "routing_runs.jsonl")
    runs = {name: {line["case"]["id"]: line for line in lines if line["setup"] == name} for name in SETUPS}
    both = [case_id for case_id in runs["before"] if case_id in runs["after"]]  # Only fair on the same trips.
    if not both:
        return "No trip is finished with both setups yet.\n"

    # A run without a plan stops early, so it is cheap and fast. That is a failure, not a saving.
    with_plan = [case_id for case_id in both if all(plan_checks(runs[name][case_id]) for name in SETUPS)]
    rows = []
    for name in SETUPS:
        chosen = [runs[name][case_id] for case_id in both]
        rows.append([
            name, str(sum(requests_on(line, BIG) for line in chosen)), str(sum(requests_on(line, SMALL) for line in chosen)),
            f"{sum(tokens(line) for line in chosen) / len(both):,.0f}", f"${sum(cost(line) for line in chosen) / len(both):.5f}",
            f"{median(line['seconds'] for line in chosen):.1f} s",
            f"{sum(bool(plan_checks(line)) for line in chosen)} of {len(both)}",
            f"{sum(passed(plan_checks(line)) for line in chosen)} of {len(both)}",
        ])
    trips = [
        [case_id, name, str(line["requests"]), f"{tokens(line):,}", f"${cost(line):.5f}", f"{line['seconds']} s",
         "yes" if passed(plan_checks(line)) else "no" if plan_checks(line) else "no plan", line["output"].get("error", "")[:80]]
        for case_id in sorted(both) for name in SETUPS for line in [runs[name][case_id]]
    ]
    commits = ", ".join(dict.fromkeys(f"`{line['commit']}`" for line in lines))
    return "\n".join([
        "# Phase 8: cost before and after model routing", "",
        f"{len(both)} of {TRIPS} trips, 1 run each. Mock travel data, caches, replay and tracing off, temperature 0. "
        f"Commit {commits}, fingerprint `{lines[0]['fingerprint']}`.", "",
        f"- **before:** `{BIG}` for every agent",
        f"- **after:** `{BIG}` for the input guardrail and the sanitizer, `{SMALL}` for the other agents", "",
        *table(["Setup", "Requests 120b", "Requests 20b", "Tokens per trip", "List price per trip", "Median time", "Delivers a plan", "Passes all checks"], rows),
        f"Cost, after compared with before: {saving(runs, both)} on all {len(both)} trips.", "",
        f"Only the {len(with_plan)} trips where both setups delivered a plan: {saving(runs, with_plan) if with_plan else 'none'}. "
        "A run without a plan stops early, so it looks cheap and fast.", "",
        "We use the free plan and pay nothing: the price is what the tokens would cost (`app/tracking.py`). "
        "Times are without our own waiting for the free limits. A failed answer reports no tokens, so its cost is missing. "
        "With this few trips, time and quality only show big differences.", "",
        "## Every trip", "",
        *table(["Trip", "Setup", "Requests", "Tokens", "List price", "Time", "Passes all checks", "Error"], trips),
    ])


# --- start ---

async def measure(meter, results, quiet=True):
    start_measurement([])  # Switches the caches, the replay and tracing off.
    config.FIXED_TODAY = TODAY
    config.LLM_MAX_RETRIES = 0  # A hidden retry would be a request that nobody counts.
    # Like in Phase 9. If Postgres is off, every trip would wait about 6 seconds for it.
    config.DATABASE_URL = ""
    llm.get_llm = meter.get_llm
    results.mkdir(parents=True, exist_ok=True)
    async with open_tools(SERVERS_NEEDED) as tools:
        await run_trips(tools, meter, results, quiet)


def main(arguments):
    if arguments == ["--fake"]:
        from tests.fakes import FakeLLM

        results = Path(tempfile.mkdtemp()) / "phase8"
        meter = limits.Meter(FakeLLM, results / "requests.jsonl", 10_000)

        async def no_wait(model, tokens):
            """The fake LLM has no limits."""

        meter.wait_for_room = no_wait
        asyncio.run(measure(meter, results, quiet=False))
        print(f"\nNothing here is a real result. Files: {results}")
        return

    if arguments:
        if len(arguments) != 2 or arguments[0] != "--go" or not arguments[1].isdigit():
            raise SystemExit("Use no option, --fake, or --go with the most requests per model, e.g. --go 80")
        # Groq once refused a request although we had sent only 9 in 60 seconds, so we send one fewer.
        limits.REQUESTS_PER_MINUTE = 8
        most = min(int(arguments[1]), limits.REQUESTS_PER_DAY)
        asyncio.run(measure(limits.Meter(llm.get_llm, RESULTS / "requests.jsonl", most), RESULTS))
        (RESULTS / "routing.md").write_text(render(RESULTS), encoding="utf-8")
    print(render(RESULTS))


if __name__ == "__main__":
    main(sys.argv[1:])

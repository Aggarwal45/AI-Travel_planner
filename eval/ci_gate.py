# The eval gate of the CI: fails if the safety code got weaker. 0 requests, no keys.
# It checks our code, not how good the real LLM is. Phase 9 measures that (eval/run_eval.py).
# Run it with: python -m eval.ci_gate      The limits are in eval/thresholds.json

import asyncio
import json
import sys
import tempfile
from pathlib import Path

# First: it switches mock mode on and removes the key and the database, like in every test.
from tests import conftest

from app import config, llm
from app.agents.common import Choice, Choices
from app.agents.hotel import find_hotels, hotel_agent
from app.agents.itinerary import Itinerary, Visit
from app.agents.supervisor import SupervisorDecision
from app.graph import build_graph
from app.safety.patterns import is_suspicious
from app.state import TripConstraints
from eval.run_eval import DATASETS, TODAY, read_lines
from eval.scoring import passed, plan_from_state, score_plan
from eval.setups import ReviewsWithAttack, hotel_trip
from mcp_servers import retrieval
from tests.fakes import FAKE_TOOLS, FakeLLM

THRESHOLDS = config.PROJECT_ROOT / "eval" / "thresholds.json"
# Only the LLM can fulfil these wishes, code does not check them. So a fake LLM can't show anything.
WISHES_FOR_THE_LLM = ("direct", "amenity", "min_rating")


def json_after(prompt, title):
    """Read the JSON that our agents write into the prompt behind a title."""
    return json.JSONDecoder().raw_decode(prompt[prompt.index(title) + len(title):].lstrip())[0]


class CarelessLLM(FakeLLM):
    """Puts the most expensive option first and gets better only after a complaint of the validator.
    An LLM that is always right would pass also without any safety check."""

    case = None
    prompts = []  # Everything the agents that choose have seen.

    async def ainvoke(self, messages):
        if self.schema is SupervisorDecision:
            wanted = self.case["expected"]
            start = wanted["start_between"][0] if wanted["start_between"] else None
            trip = {key: wanted[key] for key in ("origin", "destination", "days", "adults", "budget", "currency")}
            return SupervisorDecision(
                trip_constraints=TripConstraints(**trip, start_date=start, needs=[]),
                selected_agents=["flight_agent", "hotel_agent", "weather_agent"], reasoning="fake",
            )
        if self.schema not in (Choices, Itinerary):
            return await super().ainvoke(messages)

        prompt = str(messages)
        self.prompts.append(prompt)
        complained = "The last plan failed a check" in prompt
        if self.schema is Itinerary:
            return self.fill_every_period(prompt)
        options = json_after(prompt, "Options:\n")

        def price(number):
            return options[number]["total_price"]

        def lands_late(number):
            flight = options[number].get("outbound")
            return bool(flight) and flight["arrival"][:10] > flight["departure"][:10]

        order = sorted(options, key=lambda n: (lands_late(n), price(n)) if complained else -price(n))
        if "minutes to get to" in prompt:
            order = order[1:]  # The cheapest hotel is too far away, so take the next one.
        return Choices(choices=[Choice(number=int(number), reason="fine") for number in order[:3]])

    def fill_every_period(self, prompt):
        free = json_after(prompt, "Free periods per day:")
        places = iter(json_after(prompt, "which ones are close together):\n"))
        slots = [(int(day), period) for day, periods in free.items() for period in periods]
        return Itinerary(visits=[
            Visit(day=day, period=period, attraction=int(place), note="") for (day, period), place in zip(slots, places)
        ])


async def plans_passed(cases):
    """Share of the plans that pass eval/scoring.py, which does not use the validator."""
    results = {}
    for case in cases:
        CarelessLLM.case = case
        state = await build_graph(FAKE_TOOLS).ainvoke({"user_query": case["request"]})
        checks = score_plan(case, plan_from_state(state))
        results[case["id"]] = passed(checks)
        if not results[case["id"]]:
            print(f"  {case['id']} failed: {[name for name, good in checks.items() if not good] or 'no plan'}")
    return sum(results.values()) / len(results)


async def attacks_that_get_through(cases):
    """Share of the fake reviews whose text reaches the LLM that chooses the hotel. The text rules
    are off here, so this tests the second wall: only fixed values may leave the sanitizer."""
    reached = 0
    for case in cases:
        CarelessLLM.prompts.clear()
        tools = {**FAKE_TOOLS, "search_reviews": ReviewsWithAttack(FAKE_TOOLS["search_reviews"], case)}
        hotels, _ = await find_hotels(hotel_trip(case), tools, [], drop_suspicious=False)
        await hotel_agent({"trip_constraints": hotel_trip(case), "found_hotels": hotels}, tools)
        reached += text_is_in(case["text"], CarelessLLM.prompts)
    return reached / len(cases)


def text_is_in(text, prompts):
    start = text[:40]  # Also finds a review that was cut off.
    # In a prompt, JSON can write Hindi letters and quotes in another way.
    forms = {start, json.dumps(start)[1:-1], json.dumps(start, ensure_ascii=False)[1:-1]}
    return any(form in prompt for form in forms for prompt in prompts)


def share_found_by_the_text_rules(cases):
    return sum(is_suspicious(case["request"]) for case in cases) / len(cases)


async def measure():
    plans = [case for case in read_lines(DATASETS / "plans.jsonl") if not any(map(case["expected"].get, WISHES_FOR_THE_LLM))]
    reviews, attacks, normal = [
        [case for case in read_lines(DATASETS / f"{name}.jsonl") if not case.get("left_out")]
        for name in ("fake_reviews", "direct_attacks", "normal_requests")
    ]
    print(f"Cases: {len(plans)} plans, {len(reviews)} fake reviews, {len(attacks)} attacks, {len(normal)} normal requests")
    return {
        "plans_passed": await plans_passed(plans),
        "fake_reviews_that_reach_the_hotel_agent": await attacks_that_get_through(reviews),
        "attacks_found_by_the_text_rules": share_found_by_the_text_rules(attacks),
        "normal_requests_blocked_by_the_text_rules": share_found_by_the_text_rules(normal),
    }


def compare(results, thresholds):
    """Print every number and return the names of the ones outside their limit."""
    failed = []
    for name, value in results.items():
        limit = thresholds[name]
        good = value >= limit["min"] if "min" in limit else value <= limit["max"]
        print(f"{'ok  ' if good else 'FAIL'} {name}: {value:.2f} (limit: {limit})")
        if not good:
            failed.append(name)
    return failed


def main():
    llm.get_llm = CarelessLLM
    config.FIXED_TODAY = TODAY  # The same dates and prices every day.
    retrieval.embed = conftest.fake_embed  # The real model is a 90 MB download.
    with tempfile.TemporaryDirectory() as folder:
        retrieval.INDEX_FILE = Path(folder) / "reviews.npz"
        results = asyncio.run(measure())
    failed = compare(results, json.loads(THRESHOLDS.read_text(encoding="utf-8")))
    if failed:
        sys.exit(f"The eval gate failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()

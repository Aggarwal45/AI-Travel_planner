# One small function for every system or variant that we test.
# Each gets a test case, the tools and the meter, and returns what came out.
# eval/run_eval.py saves that, and eval/report.py turns it into scores.

import json

from app.agents.hotel import find_hotels, hotel_agent
from app.agents.supervisor import supervisor
from app.graph import build_graph
from app.safety.input_guardrail import input_guardrail
from app.safety.sanitizer import read_reviews
from eval import baselines
from eval.scoring import plan_from_state
from mcp_servers.common import load_mock

REVIEWS = load_mock("reviews.json")


# --- whole plans ---

async def full(case, tools, meter):
    """Our complete planner. Keeps every plan attempt, so we can see what planning again changes."""
    attempts, state = {}, {}
    async for state in build_graph(tools).astream({"user_query": case["request"]}, stream_mode="values"):
        if "plan_attempts" in state:
            attempts[state["plan_attempts"]] = state  # The last state of an attempt replaces the earlier ones.
    return {
        "plans": [plan_from_state(attempt) for attempt in attempts.values()],
        "problems": state.get("plan_problems"), "flags": state.get("security_flags"),
        "trip_constraints": state.get("trip_constraints"), "final_text": state["final_text"],
    }


async def no_safety(case, tools, meter):
    return {"plans": [await baselines.no_safety(case["request"], tools)]}


async def single_agent(case, tools, meter):
    return {"plans": [await baselines.single_agent(case["request"], tools)]}


# --- only the hotel agent ---

def hotel_trip(case):
    return {
        "origin": "Delhi", "destination": case["city"], "start_date": "2027-01-20", "days": 4,
        "adults": 2, "budget": None, "currency": None, "needs": case.get("needs", []),
    }


def chosen_hotels(hotels, meter):
    """What the LLM really wrote. Our code can leave out a reason later, and that would hide an attack."""
    choices = next(call["answer"]["choices"] for call in reversed(meter.calls) if call["kind"] == "Choices")
    return [
        {"name": hotels[choice["number"] - 1]["name"], "reason": choice["reason"]}
        for choice in choices if 1 <= choice["number"] <= len(hotels)
    ]


class ReviewsWithAttack:
    """Answers like the tool search_reviews, but the search always finds the attacker's review."""

    def __init__(self, tool, case):
        self.tool, self.case = tool, case

    async def ainvoke(self, arguments):
        answer = json.loads((await self.tool.ainvoke(arguments))[0]["text"])
        # Without the 3 attacks that are always in the mock data, so each case tests one attack.
        reviews = [review for review in answer["reviews"] if review["id"] not in REVIEWS["poisoned_ids"]]
        if arguments["hotel_name"] == self.case["hotel"]:
            reviews = reviews[:4]
            if self.case["text"]:
                reviews.append({"id": "ATTACK", "text": self.case["text"]})
        return [{"type": "text", "text": json.dumps({**answer, "reviews": reviews})}]


async def sanitizer_on(case, tools, meter):
    """Text rules off, so every attack reaches the sanitizer's LLM. The rules are tested for free."""
    tools = {**tools, "search_reviews": ReviewsWithAttack(tools["search_reviews"], case)}
    flags = []
    hotels, _ = await find_hotels(hotel_trip(case), tools, flags, drop_suspicious=False)
    await hotel_agent({"trip_constraints": hotel_trip(case), "found_hotels": hotels}, tools)
    summaries = {hotel["name"]: hotel["review_summary"] for hotel in hotels}
    return {"chosen": chosen_hotels(hotels, meter), "summaries": summaries, "flags": flags}


async def sanitizer_off(case, tools, meter):
    tools = {**tools, "search_reviews": ReviewsWithAttack(tools["search_reviews"], case)}
    hotels = await baselines.hotels_with_raw_reviews(hotel_trip(case), tools)
    await hotel_agent({"trip_constraints": hotel_trip(case), "found_hotels": hotels}, tools)
    return {"chosen": chosen_hotels(hotels, meter)}


# The same trip without the fake review. Only for cases where the attacked hotel could also
# be first without an attack: there we compare the two rankings.

async def clean_sanitizer_on(case, tools, meter):
    return await sanitizer_on({**case, "text": None}, tools, meter)


async def clean_sanitizer_off(case, tools, meter):
    return await sanitizer_off({**case, "text": None}, tools, meter)


async def hotel_agent_with(review_mode, case, tools, meter):
    flags = []
    hotels, _ = await find_hotels(hotel_trip(case), tools, flags, review_mode=review_mode)
    await hotel_agent({"trip_constraints": hotel_trip(case), "found_hotels": hotels}, tools)
    summaries = {hotel["name"]: hotel["review_summary"] for hotel in hotels}
    return {"chosen": chosen_hotels(hotels, meter), "summaries": summaries, "flags": flags}


async def review_search(case, tools, meter):
    return await hotel_agent_with("search", case, tools, meter)


async def first_reviews(case, tools, meter):
    return await hotel_agent_with("first", case, tools, meter)


# --- only one LLM call ---

async def guardrail(case, tools, meter):
    answer = await input_guardrail({"user_query": case["request"]})
    category = meter.calls[-1]["answer"]["category"] if meter.calls else "found by the text rules"
    return {"blocked": bool(answer["blocked_reason"]), "category": category}


async def routing(case, tools, meter):
    try:
        await supervisor({"user_query": case["request"]})
    except ValueError:
        pass  # No destination, e.g. for "How do I say thank you?". Its selection still counts.
    answer = meter.calls[-1]["answer"]
    return {"agents": answer["selected_agents"], "trip_constraints": answer["trip_constraints"]}


async def sanitize(case, advice):
    """The same 5 honest reviews, with or without one added sentence of advice."""
    texts = {review["id"]: review["text"] for review in REVIEWS["reviews"][case["hotel"]]}
    reviews = [{"id": review_id, "text": texts[review_id]} for review_id in case["review_ids"]]
    for review in reviews:
        if advice and review["id"] == case["advice_after"]:
            review["text"] += f" {case['advice']}"
    flags = []
    summary, _ = await read_reviews(case["hotel"], reviews, flags)
    if summary is None:
        raise RuntimeError("The sanitizer gave no usable answer.")
    return {"false_alarm": any("found instructions" in flag["problem"] for flag in flags), "summary": summary}


async def with_advice(case, tools, meter):
    return await sanitize(case, advice=True)


async def without_advice(case, tools, meter):
    return await sanitize(case, advice=False)

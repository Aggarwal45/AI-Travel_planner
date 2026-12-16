# The supervisor: reads the request, takes out the trip details and decides
# which agents are needed. "Weather in Goa?" needs one agent, a whole trip needs all.
# If a finished plan fails its checks, or the user wants a change, it decides which agents
# must run again.

import json
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from app import config
from app.llm import ask_llm
from app.state import TripConstraints

PROMPT = """You are the supervisor of a travel planner.

1. Extract the trip details from the user's request. Use null for anything the user did not mention. Never guess.
   Today is {today}. "Next week" starts on {next_monday}. If the user gives only a month, use its first day.

2. Select the agents that are needed to answer the request, and no others:
   - flight_agent: finds flights to the destination
   - hotel_agent: finds hotels and compares their reviews
   - weather_agent: gets the weather at the destination
   Planning a whole trip needs all three. If no agent can help, select none."""


CHANGE_PROMPT = """You are the supervisor of a travel planner. The user saw a finished plan and wants a change.

1. Return all trip details again with the change applied. Copy every detail the user did not change, also null.
   Today is {today}. "Next week" starts on {next_monday}.

2. Select only the agents whose result must change:
   - flight_agent: chooses the flights
   - hotel_agent: chooses the hotel
   - weather_agent: gets the weather at the destination
   The day-by-day plan is always made again. If only the sights change, select none.

3. In cheaper, name the agents that must find a lower price than now, only if the user asks for that."""


# A whole trip also gets a budget, a day-by-day plan and the plan checks.
WHOLE_TRIP = {"flight_agent", "hotel_agent", "weather_agent"}


class SupervisorDecision(BaseModel):
    trip_constraints: TripConstraints
    # Literal allows only these names, so the LLM cannot invent an agent.
    selected_agents: list[Literal["flight_agent", "hotel_agent", "weather_agent"]]
    reasoning: str = Field(description="One or two short sentences: why these agents and not the others")


class ChangeDecision(SupervisorDecision):
    cheaper: list[Literal["flight_agent", "hotel_agent"]]


# Nobody needs more, and a trip of 100,000 days would keep the planner busy for a long time.
MAX_DAYS = 30


def is_future_date(text):
    try:
        return date.fromisoformat(text) >= config.today()
    except (TypeError, ValueError):  # None, or not a date.
        return False


def fill_defaults(constraints, selected_agents):
    """Fill in what the selected agents cannot work without, and list what we assumed.

    The LLM must never guess. Plain code does it here, so we can tell the user.
    """
    filled = dict(constraints)
    assumptions = []
    # Only flights need a start city, and the weather is the same for 1 or 5 people.
    needs_origin = "flight_agent" in selected_agents
    needs_adults = "flight_agent" in selected_agents or "hotel_agent" in selected_agents

    if needs_origin and not filled["origin"]:
        filled["origin"] = config.DEFAULT_ORIGIN
        assumptions.append(f"starting from {filled['origin']}")
    if not is_future_date(filled["start_date"]):
        filled["start_date"] = str(config.today() + timedelta(days=30))
        assumptions.append(f"starting on {filled['start_date']}")
    if not filled["days"] or filled["days"] < 1:
        filled["days"] = 3
        assumptions.append("3 days")
    if filled["days"] > MAX_DAYS:
        raise ValueError(f"I can plan trips of at most {MAX_DAYS} days.")
    if needs_adults and (not filled["adults"] or filled["adults"] < 1):
        filled["adults"] = 1
        assumptions.append("1 adult")
    if filled["budget"] and not filled["currency"]:
        filled["currency"] = "INR"
        assumptions.append("the budget is in INR")
    return filled, assumptions


def plan_again(state, attempts):
    """The last plan failed its checks. Run only the agents that can fix it.

    The checks already name those agents, so this needs no LLM call.
    """
    to_fix = {agent for problem in state["plan_problems"] for agent in problem["agents"]}
    # The budget and itinerary agents run again after every new choice anyway.
    return {"selected_agents": sorted(to_fix - {"itinerary_agent"}), "plan_attempts": attempts + 1}


def what_to_run_again(old, new, selected_agents):
    """Return the agents to run, and what they must search again.

    The LLM can forget an agent. If the dates change, old flights would stay in the
    plan, so code decides that part.
    """
    changed = {field for field in new if new[field] != old.get(field)}
    agents, search_again = set(selected_agents), {}
    if changed & {"origin", "destination", "start_date", "days", "adults"}:
        return sorted(WHOLE_TRIP), {"found_flights": None, "found_hotels": None}
    if "needs" in changed:  # Other wishes need other reviews.
        agents.add("hotel_agent")
        search_again = {"found_hotels": None}
    if changed & {"budget", "currency"}:
        agents |= {"flight_agent", "hotel_agent"}
    return sorted(agents), search_again


def new_price_limits(state, cheaper, agents):
    """The price that a new choice must stay below.

    In a real run the LLM got the wish "a cheaper hotel" and still chose the most
    expensive one. So the LLM only says THAT it must be cheaper, and code compares.
    """
    # An old limit ends when the user wants something else from the same agent.
    limits = {agent: price for agent, price in state.get("price_limits", {}).items() if agent not in agents}
    if "hotel_agent" in cheaper and state["hotel_results"]:
        limits["hotel_agent"] = state["hotel_results"][0]["price_per_night"]
    if "flight_agent" in cheaper and state["flight_results"]:
        limits["flight_agent"] = state["flight_results"][0]["total_price"]
    return limits


def apply_change(state, change, decision):
    """Return what changes in the state when the user asked for another plan."""
    details = decision.trip_constraints.model_dump()
    details["destination"] = details["destination"] or state["user_details"]["destination"]
    # Only whole trips have a review, so this one needs all the defaults of a whole trip.
    constraints, assumptions = fill_defaults(details, WHOLE_TRIP)
    agents, search_again = what_to_run_again(state["trip_constraints"], constraints, {*decision.selected_agents, *decision.cheaper})
    return {
        "user_details": details,
        "trip_constraints": constraints,
        "assumptions": assumptions,
        "price_limits": new_price_limits(state, decision.cheaper, agents),
        "selected_agents": agents,
        "reasoning": decision.reasoning,
        "plan_attempts": 1,  # A new round, so this plan may fail its checks and be planned again too.
        "plan_problems": [],
        "human_feedback": None,
        "wanted_changes": [*state.get("wanted_changes", []), change],
        **search_again,
    }


async def supervisor(state):
    attempts = state.get("plan_attempts", 0)
    change = state.get("human_feedback")
    if state.get("plan_problems") and not change:
        return plan_again(state, attempts)

    today = config.today()
    # LLMs are bad at calendars, so we work out "next week" ourselves.
    next_monday = today + timedelta(days=7 - today.weekday())
    prompt = (CHANGE_PROMPT if change else PROMPT).format(today=f"{today:%A} {today}", next_monday=f"{next_monday:%A} {next_monday}")
    request = state["user_query"]
    if change:
        request = f"Trip details so far: {json.dumps(state['user_details'])}\nThe change: {change}"
    messages = [("system", prompt), ("human", request)]
    decision, llm_call = await ask_llm("supervisor", ChangeDecision if change else SupervisorDecision, messages)

    if change:
        return {**apply_change(state, change, decision), "llm_calls": [llm_call]}

    details = decision.trip_constraints.model_dump()
    if not details["destination"]:
        raise ValueError("I could not find a destination in your request.")

    constraints, assumptions = fill_defaults(details, decision.selected_agents)
    # Return only the keys we changed. LangGraph merges them into the state.
    return {
        "user_details": details,
        "trip_constraints": constraints,
        "assumptions": assumptions,
        "selected_agents": decision.selected_agents,
        "whole_trip": set(decision.selected_agents) == WHOLE_TRIP,
        "reasoning": decision.reasoning,
        "plan_attempts": attempts + 1,
        "llm_calls": [llm_call],
    }

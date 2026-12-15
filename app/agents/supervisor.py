# The supervisor: reads the request first, takes out the trip details and decides
# which agents are needed. "Weather in Goa?" needs one agent, a whole trip needs all.
# It writes trip_constraints, assumptions, selected_agents, reasoning and plan_attempts.

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from app import config
from app.llm import ask_llm
from app.state import TripConstraints

# Later phases call the supervisor again when a plan fails. Without a limit,
# a request that always fails would go round forever.
MAX_PLAN_ATTEMPTS = 3

PROMPT = """You are the supervisor of a travel planner.

1. Extract the trip details from the user's request. Use null for anything the user did not mention. Never guess.
   Today is {today}. "Next week" starts on {next_monday}. If the user gives only a month, use its first day.

2. Select the agents that are needed to answer the request, and no others:
   - flight_agent: finds flights to the destination
   - hotel_agent: finds hotels and compares their reviews
   - weather_agent: gets the weather at the destination
   Planning a whole trip needs all three. If no agent can help, select none."""


class SupervisorDecision(BaseModel):
    trip_constraints: TripConstraints
    # Literal allows only these names, so the LLM cannot invent an agent.
    selected_agents: list[Literal["flight_agent", "hotel_agent", "weather_agent"]]
    reasoning: str = Field(description="One or two short sentences: why these agents and not the others")


def is_future_date(text):
    try:
        return date.fromisoformat(text) >= date.today()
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
        filled["start_date"] = str(date.today() + timedelta(days=30))
        assumptions.append(f"starting on {filled['start_date']}")
    if not filled["days"] or filled["days"] < 1:
        filled["days"] = 3
        assumptions.append("3 days")
    if needs_adults and (not filled["adults"] or filled["adults"] < 1):
        filled["adults"] = 1
        assumptions.append("1 adult")
    if filled["budget"] and not filled["currency"]:
        filled["currency"] = "INR"
        assumptions.append("the budget is in INR")
    return filled, assumptions


async def supervisor(state):
    attempts = state.get("plan_attempts", 0)
    if attempts >= MAX_PLAN_ATTEMPTS:
        return {"selected_agents": [], "reasoning": f"Stopped after {attempts} attempts."}

    today = date.today()
    # LLMs are bad at calendars, so we work out "next week" ourselves.
    next_monday = today + timedelta(days=7 - today.weekday())
    prompt = PROMPT.format(today=f"{today:%A} {today}", next_monday=f"{next_monday:%A} {next_monday}")
    messages = [("system", prompt), ("human", state["user_query"])]
    decision, llm_call = await ask_llm("supervisor", SupervisorDecision, messages)

    if not decision.trip_constraints.destination:
        raise ValueError("I could not find a destination in your request.")

    constraints, assumptions = fill_defaults(
        decision.trip_constraints.model_dump(), decision.selected_agents
    )
    # Return only the keys we changed. LangGraph merges them into the state.
    return {
        "trip_constraints": constraints,
        "assumptions": assumptions,
        "selected_agents": decision.selected_agents,
        "reasoning": decision.reasoning,
        "plan_attempts": attempts + 1,
        "llm_calls": [llm_call],
    }

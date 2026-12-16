# Builds the LangGraph flow:
#   START -> input_guardrail -> supervisor -> (the selected agents, at the same time) -> join
#   join -> budget -> itinerary -> validator   for a whole trip
#   validator -> supervisor if the plan failed a check, otherwise human_review (waits for the user)
#   human_review -> final_response -> output_guardrail -> END   if the user approves
#   human_review -> input_guardrail -> supervisor               if the user wants a change
# With a review: python -m app.cli "..."    Without one (can also record and replay a trip): python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"

import asyncio
import sys
import time
from functools import partial

from langchain_core.tools import ToolException
from langgraph.graph import END, START, StateGraph

from app.agents.budget import budget_agent
from app.agents.final_response import final_response
from app.agents.flight import flight_agent
from app.agents.hotel import hotel_agent
from app.agents.itinerary import itinerary_agent
from app.agents.supervisor import supervisor
from app.agents.weather import weather_agent
from app.human_review import approve_by_itself, human_review
from app.llm_replay import finish_trip, start_trip
from app.mcp_client import open_tools
from app.safety.input_guardrail import input_guardrail
from app.safety.output_guardrail import output_guardrail
from app.safety.validator import validator
from app.state import TravelState
from app.summary import render_run_info
from app.tracing import send_traces, trace_settings

SERVERS_NEEDED = ["flights", "hotels", "weather", "currency", "maps"]

# The agents the supervisor can select. They do not need each other, so they
# can run at the same time.
AGENTS = {
    "flight_agent": flight_agent,
    "hotel_agent": hotel_agent,
    "weather_agent": weather_agent,
}


# Without a limit, a plan that always fails its checks would go round forever.
MAX_PLAN_ATTEMPTS = 3


def after_input_guardrail(state: TravelState):
    if not state["blocked_reason"]:
        return "supervisor"
    # A refused change must not throw away a finished plan. Show it again with the reason.
    return "human_review" if state.get("human_feedback") else "blocked"


def blocked(state: TravelState) -> dict:
    """A bad request ends here. No agent and no tool has seen it."""
    return {"final_text": f"Sorry, I cannot do this. {state['blocked_reason']}"}


def after_supervisor(state: TravelState):
    """Tell LangGraph which nodes run next. Several names = they run together."""
    if state["selected_agents"]:
        return state["selected_agents"]
    # Planning again can need only a new itinerary. Then no agent runs before it.
    return "budget_agent" if state["whole_trip"] else "final_response"


def join(state: TravelState) -> dict:
    """The meeting point: runs once, after all selected agents have finished.
    It changes nothing. It only makes the next step wait for everybody."""
    return {}


def after_join(state: TravelState):
    """A whole trip gets a budget and a day-by-day plan. A single question does not."""
    return "budget_agent" if state["whole_trip"] else "final_response"


def after_validator(state: TravelState):
    """Plan again only if an agent can fix a problem and we have attempts left."""
    can_fix = any(problem["agents"] for problem in state["plan_problems"])
    if can_fix and state["plan_attempts"] < MAX_PLAN_ATTEMPTS:
        return "supervisor"
    return "human_review"


def after_human_review(state: TravelState):
    return "input_guardrail" if state["human_feedback"] else "final_response"


def build_graph(tools, memory=None):
    """Connect the nodes with edges and return a graph we can run.

    memory = where the state is saved after every step. Waiting for a person needs it, so
    without a memory the plan is approved by itself (for the evaluation and the recording).
    """
    builder = StateGraph(TravelState)

    builder.add_node("input_guardrail", input_guardrail)
    builder.add_node("blocked", blocked)
    builder.add_node("supervisor", supervisor)
    builder.add_node("join", join)
    builder.add_node("validator", validator)
    builder.add_node("human_review", human_review if memory else approve_by_itself)
    builder.add_node("final_response", final_response)
    builder.add_node("output_guardrail", output_guardrail)
    # LangGraph calls a node with the state only. partial fills in "tools" now.
    builder.add_node("budget_agent", partial(budget_agent, tools=tools))
    builder.add_node("itinerary_agent", partial(itinerary_agent, tools=tools))
    for name, agent in AGENTS.items():
        builder.add_node(name, partial(agent, tools=tools))
        # One edge per agent. add_edge([all agents], "join") would wait for ALL of
        # them, so join would never run when the supervisor selects only one.
        builder.add_edge(name, "join")

    # Normal edges always go to the same node.
    builder.add_edge(START, "input_guardrail")
    builder.add_edge("budget_agent", "itinerary_agent")
    builder.add_edge("itinerary_agent", "validator")
    builder.add_edge("final_response", "output_guardrail")
    builder.add_edge("output_guardrail", END)
    builder.add_edge("blocked", END)

    # Conditional edges call a function that picks the way while the graph is
    # running. The list names every place it may go to.
    builder.add_conditional_edges("input_guardrail", after_input_guardrail, ["blocked", "supervisor", "human_review"])
    builder.add_conditional_edges("supervisor", after_supervisor, [*AGENTS, "budget_agent", "final_response"])
    builder.add_conditional_edges("join", after_join, ["budget_agent", "final_response"])
    builder.add_conditional_edges("validator", after_validator, ["supervisor", "human_review"])
    builder.add_conditional_edges("human_review", after_human_review, ["input_guardrail", "final_response"])
    return builder.compile(checkpointer=memory)


async def plan_trip(tools, user_query, settings=None):
    """Run the whole graph once, without a review, and return the final state.
    settings = e.g. where to send the trace. Tests and measurements give none."""
    start_trip(user_query)
    state = await build_graph(tools).ainvoke({"user_query": user_query}, settings)
    finish_trip()
    return state


async def main(user_query):
    print("Starting the MCP servers...")
    started = time.perf_counter()
    async with open_tools(SERVERS_NEEDED) as tools:
        print(f"MCP startup: {time.perf_counter() - started:.1f}s (once per program)")

        started = time.perf_counter()
        try:
            state = await plan_trip(tools, user_query, trace_settings())
        except (ValueError, RuntimeError, ToolException) as error:
            print(f"Sorry, I could not plan this trip. {error}")
            return
        finally:
            send_traces()
        print(f"Planning: {time.perf_counter() - started:.1f}s")
        print(f"\n{state['final_text']}\n\n{render_run_info(state)}")


# This part runs only for "python -m app.graph", not when a test imports the file.
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"')
        sys.exit(1)

    asyncio.run(main(sys.argv[1]))

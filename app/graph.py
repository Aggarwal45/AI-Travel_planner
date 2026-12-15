# Builds the LangGraph flow:
#   START -> supervisor -> (only the agents it selected, at the same time) -> join -> END
# Run it with: python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"

import asyncio
import sys
import time
from functools import partial

from langchain_core.tools import ToolException
from langgraph.graph import END, START, StateGraph

from app.agents.flight import flight_agent
from app.agents.hotel import hotel_agent
from app.agents.supervisor import supervisor
from app.agents.weather import weather_agent
from app.llm_replay import finish_trip, start_trip
from app.mcp_client import open_tools
from app.state import TravelState

# The servers our agents need now. Phase 4 adds currency and maps.
SERVERS_NEEDED = ["flights", "hotels", "weather"]

AGENTS = {
    "flight_agent": flight_agent,
    "hotel_agent": hotel_agent,
    "weather_agent": weather_agent,
}


def choose_next(state: TravelState):
    """Tell LangGraph which nodes run next. Several names = they run together."""
    return state["selected_agents"] or END


def join(state: TravelState) -> dict:
    """The meeting point: runs once, after all selected agents have finished.
    It changes nothing now. Phase 4 continues from here with the budget agent."""
    return {}


def build_graph(tools):
    """Connect the nodes with edges and return a graph we can run."""
    builder = StateGraph(TravelState)

    builder.add_node("supervisor", supervisor)
    builder.add_node("join", join)
    builder.add_edge(START, "supervisor")
    # A conditional edge: choose_next picks the way while the graph is running.
    # The list names every place it may go to.
    builder.add_conditional_edges("supervisor", choose_next, [*AGENTS, END])

    for name, agent in AGENTS.items():
        # LangGraph calls a node with the state only. partial fills in "tools" now.
        builder.add_node(name, partial(agent, tools=tools))
        # One edge per agent. add_edge([all agents], "join") would wait for ALL of
        # them, so join would never run when the supervisor selects only one.
        builder.add_edge(name, "join")

    builder.add_edge("join", END)
    return builder.compile()


def print_summary(state):
    if not state["selected_agents"]:
        print(f"\nNone of my agents can help with this request. {state['reasoning']}")
        return

    trip = state["trip_constraints"]
    print(f"\nTrip: {trip['days']} days in {trip['destination']}, from {trip['start_date']}")
    if state["assumptions"]:
        print(f"You did not say, so I assumed: {', '.join(state['assumptions'])}")
    print(f"Agents: {', '.join(state['selected_agents'])}. {state['reasoning']}")

    # An agent that was not selected wrote nothing, so its key is missing.
    if "flight_results" in state:
        print("\nFlights:")
        for flight in state["flight_results"]:
            print(f"  {flight['airline']} {flight['flight_number']}, {flight['departure']}, INR {flight['total_price']}")
            print(f"    {flight['reason']}")

    if "hotel_results" in state:
        print("\nHotels:")
        for hotel in state["hotel_results"]:
            print(f"  {hotel['name']}, rating {hotel['rating']}, INR {hotel['total_price']} in total")
            print(f"    {hotel['reason']}")

    if "weather_info" in state:
        print(f"\nWeather: {state['weather_info']}")

    print("\nLLM calls:")
    for call in state["llm_calls"]:
        # source is llm, cache or recording. Only llm uses one of our daily requests.
        print(f"  {call['agent']} ({call['model']}): {call['seconds']}s from {call['source']}")


async def plan_trip(tools, user_query):
    """Run the whole graph once and return the final state."""
    start_trip(user_query)
    state = await build_graph(tools).ainvoke({"user_query": user_query})
    finish_trip()
    return state


async def main(user_query):
    print("Starting the MCP servers...")
    started = time.perf_counter()
    async with open_tools(SERVERS_NEEDED) as tools:
        print(f"MCP startup: {time.perf_counter() - started:.1f}s (once per program)")

        started = time.perf_counter()
        try:
            state = await plan_trip(tools, user_query)
        except (ValueError, RuntimeError, ToolException) as error:
            print(f"Sorry, I could not plan this trip. {error}")
            return
        print(f"Planning: {time.perf_counter() - started:.1f}s")
        print_summary(state)


# This part runs only for "python -m app.graph", not when a test imports the file.
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"')
        sys.exit(1)

    asyncio.run(main(sys.argv[1]))

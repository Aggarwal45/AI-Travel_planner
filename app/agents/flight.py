# Flight agent: searches flights to the destination and lets the LLM pick the
# best ones. Reads trip_constraints, writes flight_results.
# It only looks at the outbound flight. Phase 4 adds the flight home.

from app.agents.common import call_tool, choose_best


async def flight_agent(state, tools):
    trip = state["trip_constraints"]

    found = await call_tool(
        tools, "search_flights",
        origin=trip["origin"],
        destination=trip["destination"],
        date=trip["start_date"],
        adults=trip["adults"],
    )

    task = (
        f"You help plan a {trip['days']} day trip from {trip['origin']} to {trip['destination']}. "
        f"Total budget: {trip['budget']} {trip['currency']} (None means not given). "
        f"Compare these flights by price, travel time and stops. Prices are in INR."
    )
    best, llm_calls = await choose_best("flight_agent", found["flights"], task)
    return {"flight_results": best, "llm_calls": llm_calls}

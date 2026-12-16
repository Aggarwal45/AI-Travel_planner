# Flight agent: searches flights there and back, and lets the LLM rank the best
# round trips. Reads trip_constraints, writes flight_results.
# Each result has "outbound", "return", "total_price", "strengths" and "reason".

from datetime import datetime

from app.agents.common import call_tool, choose_best, feedback, leave_out_wrong_price_claims, only_cheaper, trip_dates


def round_trips(outbound_flights, return_flights):
    """Combine every flight there with every flight back, and add up the price."""
    options = []
    for outbound in outbound_flights:
        for back in return_flights:
            # On a one day trip you could otherwise fly home before you arrive.
            # The times look like "2027-01-14 09:30", so comparing the text works.
            if back["departure"] > outbound["arrival"]:
                options.append({
                    "outbound": outbound,
                    "return": back,
                    "total_price": outbound["total_price"] + back["total_price"],
                })
    return options


def price(option):
    return option["total_price"]


def flying_minutes(option):
    return option["outbound"]["duration_minutes"] + option["return"]["duration_minutes"]


def time_there(option):
    arrival = datetime.fromisoformat(option["outbound"]["arrival"])
    departure = datetime.fromisoformat(option["return"]["departure"])
    return departure - arrival


def candidates(options):
    """Keep at most 3 round trips: the cheapest, the fastest and the longest stay.

    3 flights each way already make 9 round trips, and the LLM failed every time
    with 9 options. Finding the lowest number is a job for code anyway.
    """
    if not options:
        return []
    winners = [
        ("lowest price", min(options, key=price)),
        ("shortest flights", min(options, key=flying_minutes)),
        ("most time at the destination", max(options, key=time_there)),
    ]
    kept = []
    for strength, winner in winners:
        if winner not in kept:
            winner["strengths"] = []
            kept.append(winner)
        winner["strengths"].append(strength)  # One round trip can win more than once.
    return kept


async def find_flights(trip, tools, flags):
    first_day, last_day = trip_dates(trip)
    there = await call_tool(
        tools, flags, "search_flights",
        origin=trip["origin"], destination=trip["destination"],
        date=str(first_day), adults=trip["adults"],
    )
    back = await call_tool(
        tools, flags, "search_flights",
        origin=trip["destination"], destination=trip["origin"],
        date=str(last_day), adults=trip["adults"],
    )
    return candidates(round_trips(there["flights"], back["flights"]))


async def flight_agent(state, tools):
    trip = state["trip_constraints"]
    flags = []
    # When we plan again, the flights are the same, so we do not search again.
    options = state.get("found_flights")
    if options is None:
        options = await find_flights(trip, tools, flags)

    task = (
        f"You help plan a {trip['days']} day trip from {trip['origin']} to {trip['destination']}. "
        f"Total budget: {trip['budget']} {trip['currency']} (None means not given). "
        f"Compare these round trips by price, travel time and stops. Prices are in INR."
        f"{feedback(state, 'flight_agent')}"
    )
    best, llm_calls = await choose_best(
        "flight_agent", only_cheaper(state, "flight_agent", options, "total_price"), task
    )
    leave_out_wrong_price_claims(best, options)
    return {
        "flight_results": best,
        "found_flights": options,
        "security_flags": flags,
        "llm_calls": llm_calls,
    }

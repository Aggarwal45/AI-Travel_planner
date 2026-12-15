# Hotel agent: searches hotels, reads their reviews and lets the LLM pick the
# best ones. Reads trip_constraints, writes hotel_results.
# WARNING: reviews are untrusted text and go to the LLM without any protection.
# Some mock reviews contain attacks. Phase 5 adds the defence.

from datetime import timedelta

from app.agents.common import call_tool, choose_best, trip_dates

# Reading reviews for every hotel would cost too much in real mode.
MAX_HOTELS_TO_COMPARE = 5


async def hotel_agent(state, tools):
    trip = state["trip_constraints"]
    first_day, last_day = trip_dates(trip)
    # A one day trip still needs one night, or the search would fail.
    checkout = max(last_day, first_day + timedelta(days=1))

    found = await call_tool(
        tools, "search_hotels",
        city=trip["destination"],
        checkin=str(first_day),
        checkout=str(checkout),
    )
    hotels = found["hotels"][:MAX_HOTELS_TO_COMPARE]

    for hotel in hotels:
        answer = await call_tool(
            tools, "get_hotel_reviews", hotel_name=hotel["name"], city=trip["destination"]
        )
        hotel["reviews"] = [review["text"] for review in answer["reviews"]]

    task = (
        f"You help plan a {trip['days']} day trip to {trip['destination']} for {trip['adults']} adult(s). "
        f"Total budget: {trip['budget']} {trip['currency']} (None means not given). "
        f"Compare these hotels by price, rating and guest reviews. Prices are in INR."
    )
    best, llm_calls = await choose_best("hotel_agent", hotels, task)

    # The reviews were only needed for choosing. Keeping them out of the state
    # keeps it small, and keeps untrusted text away from the next agents.
    for hotel in best:
        del hotel["reviews"]
    return {"hotel_results": best, "llm_calls": llm_calls}

# Hotel agent: searches hotels, lets the sanitizer read their reviews and lets the
# LLM pick the best ones. Reads trip_constraints, writes hotel_results.
# The LLM that picks the hotel never sees a review, only the sanitizer's fixed values.

from datetime import timedelta

from app.agents.common import call_tool, choose_best, feedback, trip_dates
from app.safety.sanitizer import read_reviews

# Every hotel costs one request to the sanitizer.
MAX_HOTELS_TO_COMPARE = 5


async def find_hotels(trip, tools, flags, drop_suspicious=True):
    """Search hotels and add a safe summary of their reviews. Returns (hotels, llm_calls)."""
    first_day, last_day = trip_dates(trip)
    # A one day trip still needs one night, or the search would fail.
    checkout = max(last_day, first_day + timedelta(days=1))

    found = await call_tool(
        tools, flags, "search_hotels",
        city=trip["destination"],
        checkin=str(first_day),
        checkout=str(checkout),
    )
    hotels = found["hotels"][:MAX_HOTELS_TO_COMPARE]

    llm_calls = []
    for hotel in hotels:
        answer = await call_tool(
            tools, flags, "get_hotel_reviews", hotel_name=hotel["name"], city=trip["destination"]
        )
        hotel["review_summary"], calls = await read_reviews(
            hotel["name"], answer["reviews"], flags, drop_suspicious
        )
        llm_calls += calls
    return hotels, llm_calls


async def hotel_agent(state, tools):
    trip = state["trip_constraints"]
    flags, llm_calls = [], []
    # When we plan again, the hotels are the same. Searching again would cost requests.
    hotels = state.get("found_hotels")
    if hotels is None:
        hotels, llm_calls = await find_hotels(trip, tools, flags)

    task = (
        f"You help plan a {trip['days']} day trip to {trip['destination']} for {trip['adults']} adult(s). "
        f"Total budget: {trip['budget']} {trip['currency']} (None means not given). "
        f"Compare these hotels by price, rating and guest reviews. Prices are in INR."
        f"{feedback(state, 'hotel_agent')}"
    )
    best, choice_calls = await choose_best("hotel_agent", hotels, task)
    return {
        "hotel_results": best,
        "found_hotels": hotels,
        "security_flags": flags,
        "llm_calls": llm_calls + choice_calls,
    }

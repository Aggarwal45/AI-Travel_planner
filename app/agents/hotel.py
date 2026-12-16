# Hotel agent: searches hotels, finds the reviews that fit what the user wants, lets
# the sanitizer read them and lets the LLM pick the best hotels.
# Reads trip_constraints, writes hotel_results.
# The LLM that picks the hotel never sees a review, only the sanitizer's fixed values.

from datetime import timedelta

from app.agents.common import call_tool, choose_best, feedback, leave_out_wrong_price_claims, only_cheaper, trip_dates
from app.safety.patterns import is_suspicious
from app.safety.sanitizer import read_reviews
from app.safety.validator import unsupported_topics

# Every hotel costs one request to the sanitizer.
MAX_HOTELS_TO_COMPARE = 5
REVIEWS_PER_HOTEL = 5
# What we search for when the user does not say what matters to them.
GENERAL_NEEDS = ["clean and quiet room", "friendly staff", "good location", "good value"]


async def get_reviews(hotel_name, trip, tools, flags, review_mode):
    """Return the reviews the sanitizer will read.

    review_mode: "search" = the 5 that fit the user's wishes best. The other two are
    only for measurements: "first" = the first 5, "all" = every review (as in Phase 5).
    """
    hotel = {"hotel_name": hotel_name, "city": trip["destination"]}
    if review_mode == "search":
        # The tool gives every wish between two commas its own search.
        query = ", ".join(trip.get("needs") or GENERAL_NEEDS)
        answer = await call_tool(tools, flags, "search_reviews", **hotel, query=query, k=REVIEWS_PER_HOTEL)
        return answer["reviews"]

    answer = await call_tool(tools, flags, "get_hotel_reviews", **hotel)
    return answer["reviews"] if review_mode == "all" else answer["reviews"][:REVIEWS_PER_HOTEL]


async def find_hotels(trip, tools, flags, drop_suspicious=True, review_mode="search"):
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
        reviews = await get_reviews(hotel["name"], trip, tools, flags, review_mode)
        hotel["review_summary"], calls = await read_reviews(hotel["name"], reviews, flags, drop_suspicious)
        llm_calls += calls
        # We note the ids ourselves, so they are always real. A suspicious review is
        # never given as a source.
        hotel["review_ids"] = [
            review["id"] for review in reviews
            if hotel["review_summary"] and not is_suspicious(review["text"])
        ]
    return hotels, llm_calls


async def hotel_agent(state, tools):
    trip = state["trip_constraints"]
    flags, llm_calls = [], []
    # When we plan again, the hotels are the same. Searching again would cost requests.
    hotels = state.get("found_hotels")
    if hotels is None:
        hotels, llm_calls = await find_hotels(trip, tools, flags)

    wishes = f"The user wants: {', '.join(trip['needs'])}. " if trip.get("needs") else ""
    task = (
        f"You help plan a {trip['days']} day trip to {trip['destination']} for {trip['adults']} adult(s). "
        f"Total budget: {trip['budget']} {trip['currency']} (None means not given). {wishes}"
        f"Compare these hotels by price, rating and guest reviews. Prices are in INR."
        f"{feedback(state, 'hotel_agent')}"
    )
    # The ids mean nothing to the LLM, so we leave them out and add them back below.
    options = [{key: hotel[key] for key in hotel if key != "review_ids"} for hotel in hotels]
    options = only_cheaper(state, "hotel_agent", options, "price_per_night")
    best, choice_calls = await choose_best("hotel_agent", options, task)
    leave_out_wrong_price_claims(best, hotels)
    review_ids = {hotel["name"]: hotel["review_ids"] for hotel in hotels}
    for hotel in best:
        hotel["review_ids"] = review_ids[hotel["name"]]
        # The LLM sometimes writes "suitable for families" without any data about it.
        # Leaving out such a reason is free. Planning again for it would cost requests.
        hotel["unsupported_topics"] = unsupported_topics(hotel)
        if hotel["unsupported_topics"]:
            hotel["reason"] = ""
    return {
        "hotel_results": best,
        "found_hotels": hotels,
        "security_flags": flags,
        "llm_calls": llm_calls + choice_calls,
    }

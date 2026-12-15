# Budget agent: adds up the cost of the best flight, the best hotel and the daily
# costs, and compares the total with the user's budget. Writes budget_analysis.
# It does not use the LLM: LLMs make mistakes with numbers, Python does not.

import math

from app.agents.common import call_tool

ADULTS_PER_ROOM = 2


async def convert(tools, flags, amount, from_currency, to_currency):
    if from_currency == to_currency:
        return amount
    answer = await call_tool(
        tools, flags, "convert", amount=amount, from_currency=from_currency, to_currency=to_currency
    )
    return answer["converted"]


def cheapest(options):
    return min(options, key=lambda option: option["total_price"])


def is_within_budget(total, budget, missing):
    """True, False, or None when we cannot know."""
    if budget is None:
        return None
    if total > budget:
        return False
    # The total fits, but a missing price could still push it over.
    return None if missing else True


async def budget_agent(state, tools):
    trip = state["trip_constraints"]
    flights, hotels = state["flight_results"], state["hotel_results"]
    currency = trip["currency"] or "INR"
    # The hotel price is for one room, however many adults travel.
    rooms = math.ceil(trip["adults"] / ADULTS_PER_ROOM)

    flags = []
    costs = {}
    missing = []
    # Number 0 is the option the LLM liked best. Our tools give prices in INR.
    if flights:
        costs["flights"] = await convert(tools, flags, flights[0]["total_price"], "INR", currency)
    else:
        missing.append("flights")
    if hotels:
        costs["hotel"] = await convert(tools, flags, hotels[0]["total_price"] * rooms, "INR", currency)
    else:
        missing.append("hotel")

    daily = await call_tool(tools, flags, "get_daily_cost", city=trip["destination"])
    daily_total = daily["amount"] * trip["days"] * trip["adults"]
    costs["daily costs"] = await convert(tools, flags, daily_total, daily["currency"], currency)

    total = round(sum(costs.values()), 2)
    # What the cheapest options would save. They come from the search results, so
    # every tip is real. The validator also uses this to see if the budget is possible.
    savings = []
    if flights:
        option = cheapest(state["found_flights"])
        saved = flights[0]["total_price"] - option["total_price"]
        if saved > 0:
            name = f"{option['outbound']['flight_number']} and {option['return']['flight_number']}"
            savings.append({
                "change": f"fly with {name}",
                "saves": await convert(tools, flags, saved, "INR", currency),
            })
    if hotels:
        option = cheapest(state["found_hotels"])
        saved = hotels[0]["total_price"] - option["total_price"]
        if saved > 0:
            savings.append({
                "change": f"stay at {option['name']}",
                "saves": await convert(tools, flags, saved * rooms, "INR", currency),
            })

    return {"budget_analysis": {
        "currency": currency,
        "costs": costs,
        "daily_cost": daily,  # Kept with its source, so we can tell the user it is a guess.
        "total": total,
        "budget": trip["budget"],
        "within_budget": is_within_budget(total, trip["budget"], missing),
        "rooms": rooms,
        "missing": missing,
        "savings": savings,
    }, "security_flags": flags}

# Budget agent: adds up the cost of the best flight, the best hotel and the daily
# costs, and compares the total with the user's budget. Writes budget_analysis.
# It does not use the LLM: LLMs make mistakes with numbers, Python does not.

import math

from app.agents.common import call_tool

ADULTS_PER_ROOM = 2


async def convert(tools, amount, from_currency, to_currency):
    if from_currency == to_currency:
        return amount
    answer = await call_tool(
        tools, "convert", amount=amount, from_currency=from_currency, to_currency=to_currency
    )
    return answer["converted"]


def biggest_saving(options):
    """Return (cheapest option, how much it saves compared with the first one)."""
    cheapest = min(options, key=lambda option: option["total_price"])
    return cheapest, options[0]["total_price"] - cheapest["total_price"]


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

    costs = {}
    missing = []
    # Number 0 is the option the LLM liked best. Our tools give prices in INR.
    if flights:
        costs["flights"] = await convert(tools, flights[0]["total_price"], "INR", currency)
    else:
        missing.append("flights")
    if hotels:
        costs["hotel"] = await convert(tools, hotels[0]["total_price"] * rooms, "INR", currency)
    else:
        missing.append("hotel")

    daily = await call_tool(tools, "get_daily_cost", city=trip["destination"])
    daily_total = daily["amount"] * trip["days"] * trip["adults"]
    costs["daily costs"] = await convert(tools, daily_total, daily["currency"], currency)

    total = round(sum(costs.values()), 2)
    within_budget = is_within_budget(total, trip["budget"], missing)

    savings = []
    if within_budget is False:
        # Only compares options the agents already found, so every tip is real.
        if flights:
            option, saved = biggest_saving(flights)
            if saved > 0:
                name = f"{option['outbound']['flight_number']} and {option['return']['flight_number']}"
                savings.append({"change": f"fly with {name}", "saves": await convert(tools, saved, "INR", currency)})
        if hotels:
            option, saved = biggest_saving(hotels)
            if saved > 0:
                savings.append({
                    "change": f"stay at {option['name']}",
                    "saves": await convert(tools, saved * rooms, "INR", currency),
                })

    return {"budget_analysis": {
        "currency": currency,
        "costs": costs,
        "daily_cost": daily,  # Kept with its source, so we can tell the user it is a guess.
        "total": total,
        "budget": trip["budget"],
        "within_budget": within_budget,
        "rooms": rooms,
        "missing": missing,
        "savings": savings,
    }}

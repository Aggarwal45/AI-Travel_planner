# Safety layer 3: checks the finished plan with plain Python, without an LLM.
# Code checks are exact, free and always give the same answer.
# Writes plan_problems. Each problem names the agents that could fix it. An empty
# list of agents means: planning again would not help.

import re
from datetime import date, datetime, timedelta

# Nobody wants to travel longer than this before the first visit of the day.
MAX_FIRST_TRIP_MINUTES = 90

# Words that only fit one part of the day.
TIME_WORDS = {
    "morning": r"\b(sunrise|breakfast|before lunch|morning|early|before noon)\b",
    "afternoon": r"\b((?<!before )lunch|afternoon|midday)\b",
    "evening": r"\b(sunset|dinner|evening|night|nightlife)\b",
}

# What a hotel reason can say about the topics of the review summary. There is no "family"
# topic in the summary, so a reason can never take that from the reviews.
# facilities and value are missing here: amenities and price are known without reviews.
REVIEW_TOPIC_WORDS = {
    "cleanliness": r"\b(clean\w*|spotless)\b",
    "quietness": r"\b(quiet\w*|peaceful|silent|noisy|noise)\b",
    "staff": r"\b(staff|service)\b",
    "location": r"\b(location|metro|subway|station)\b",
    "food": r"\b(food|breakfast|restaurants?)\b",
    "family": r"\b(famil\w*|kids?|child\w*)\b",
}


# "not the cheapest" is no claim that it is the cheapest.
CHEAPEST_WORDS = r"(?<!not the )\b(cheapest|lowest (total )?(price|cost|fare)|least expensive)\b"
CHEAPER_WORDS = r"\b(cheaper|less expensive)\b"


def problem(check, message, agents):
    return {"check": check, "message": message, "agents": agents}


def tip_fits(note, period):
    """False if a tip talks about another part of the day, like "visit early" in the evening."""
    mentioned = [name for name, words in TIME_WORDS.items() if re.search(words, note, re.IGNORECASE)]
    return not mentioned or period in mentioned


def unsupported_topics(hotel):
    """Return the topics in the reason that no review and no other hotel data mentions."""
    summary = hotel.get("review_summary") or {}
    # "breakfast" or "kids club" can also be an amenity, and then no review is needed.
    other_data = f"{hotel['name']} {hotel.get('area')} {hotel.get('amenities')}"
    return [
        topic for topic, words in REVIEW_TOPIC_WORDS.items()
        if re.search(words, hotel["reason"], re.IGNORECASE)
        and not re.search(words, other_data, re.IGNORECASE)
        and summary.get(topic, "not mentioned") == "not mentioned"
    ]


def wrong_price_claim(reason, price, all_prices):
    """True if a reason says "cheapest" or "cheaper", but the real prices say something else."""
    if re.search(CHEAPEST_WORDS, reason, re.IGNORECASE) and price > min(all_prices):
        return True
    # We do not know what it is compared with. It is surely wrong only if nothing costs more.
    return bool(re.search(CHEAPER_WORDS, reason, re.IGNORECASE)) and price >= max(all_prices)


def check_budget(state):
    budget = state["budget_analysis"]
    if budget["within_budget"] is not False:
        return []
    currency, total, limit = budget["currency"], budget["total"], budget["budget"]
    cheapest = total - sum(tip["saves"] for tip in budget["savings"])
    if cheapest > limit:
        return [problem(
            "budget",
            f"Over budget. Even the cheapest options we found cost {currency} {cheapest:,.0f}, "
            f"and the budget is {currency} {limit:,.0f}.",
            [],
        )]
    return [problem(
        "budget",
        f"The plan costs {currency} {total:,.0f}, which is {currency} {total - limit:,.0f} over the budget. "
        f"Put a cheaper option first.",
        ["flight_agent", "hotel_agent"],
    )]


def check_cheaper(state):
    """The user asked for something cheaper. Say it if there was nothing."""
    limits, problems = state.get("price_limits", {}), []
    for agent, results, price_key, name in [
        ("hotel_agent", "hotel_results", "price_per_night", "hotel"),
        ("flight_agent", "flight_results", "total_price", "flight"),
    ]:
        if agent in limits and state[results] and state[results][0][price_key] >= limits[agent]:
            problems.append(problem("cheaper", f"We found no cheaper {name}.", []))
    return problems


def check_complete(state):
    return [
        problem("complete", f"We found no {name} for this trip.", [])
        for name in state["budget_analysis"]["missing"]
    ]


def check_map(state):
    """No agents: the user decides, and planning again would only cost requests."""
    if not state.get("map_failed"):
        return []
    return [problem("map", "The map service did not answer, so sightseeing places are missing.", [])]


def check_days(state):
    trip = state["trip_constraints"]
    first_day = date.fromisoformat(trip["start_date"])
    expected = [str(first_day + timedelta(days=n)) for n in range(trip["days"])]
    if [day["date"] for day in state["itinerary_plan"]] == expected:
        return []
    return [problem("days", f"The plan must have exactly {trip['days']} days.", ["itinerary_agent"])]


def check_arrival(state):
    """The flight must land on the day of the hotel check-in, or a paid night is lost."""
    if not state["flight_results"]:
        return []
    first_day = state["trip_constraints"]["start_date"]

    def lands_in_time(option):
        return option["outbound"]["arrival"][:10] <= first_day

    if lands_in_time(state["flight_results"][0]):
        return []
    can_fix = any(lands_in_time(option) for option in state["found_flights"])
    return [problem(
        "arrival",
        "The flight lands after the day of the hotel check-in. Put a flight that lands on the first day first.",
        ["flight_agent"] if can_fix else [],
    )]


def check_repeats(state):
    places = [slot["place"] for day in state["itinerary_plan"] for slot in day["slots"]]
    repeated = sorted({place for place in places if places.count(place) > 1})
    return [problem("repeats", f"{place} is in the plan more than once.", ["itinerary_agent"]) for place in repeated]


def check_travel(state):
    problems = []
    for day in state["itinerary_plan"]:
        previous_end = None
        for slot in day["slots"]:
            available = MAX_FIRST_TRIP_MINUTES
            # A long way from the hotel can also mean that the hotel is badly placed.
            agents = ["hotel_agent", "itinerary_agent"]
            if previous_end:
                gap = datetime.strptime(slot["start"], "%H:%M") - datetime.strptime(previous_end, "%H:%M")
                available = gap.seconds // 60
                agents = ["itinerary_agent"]
            if slot["travel_minutes"] is not None and slot["travel_minutes"] > available:
                problems.append(problem(
                    "travel",
                    f"Day {day['day']}: it takes {slot['travel_minutes']} minutes to get to {slot['place']}, "
                    f"but there are only {available}.",
                    agents,
                ))
            previous_end = slot["end"]
    return problems


def check_grounding(state):
    """Every flight, hotel, place and price must exist in what the tools returned."""
    problems = []
    flights = [(f["outbound"], f["return"], f["total_price"]) for f in state["found_flights"]]
    for flight in state["flight_results"]:
        if (flight["outbound"], flight["return"], flight["total_price"]) not in flights:
            problems.append(problem("grounding", "A flight is not in the search results.", ["flight_agent"]))

    hotels = [(hotel["name"], hotel["total_price"]) for hotel in state["found_hotels"]]
    for hotel in state["hotel_results"]:
        if (hotel["name"], hotel["total_price"]) not in hotels:
            problems.append(problem("grounding", f"{hotel['name']} at this price is not in the search results.", ["hotel_agent"]))

    for day in state["itinerary_plan"]:
        for slot in day["slots"]:
            if slot["place"] not in state["found_places"]:
                problems.append(problem("grounding", f"{slot['place']} is not in the search results.", ["itinerary_agent"]))

    budget = state["budget_analysis"]
    if abs(sum(budget["costs"].values()) - budget["total"]) > 0.01:
        problems.append(problem("grounding", "The total is not the sum of the costs.", []))
    return problems


def check_tips(state):
    return [
        problem("tips", f"The tip for {slot['place']} does not fit the {slot['period']}.", ["itinerary_agent"])
        for day in state["itinerary_plan"] for slot in day["slots"]
        if not tip_fits(slot["note"], slot["period"])
    ]


def check_price_claims(state):
    problems = []
    for agent, results, found in [
        ("hotel_agent", "hotel_results", "found_hotels"), ("flight_agent", "flight_results", "found_flights"),
    ]:
        prices = [option["total_price"] for option in state[found]]
        problems += [
            problem("price claims", "A reason says cheap, but the price says something else.", [agent])
            for option in state[results] if wrong_price_claim(option["reason"], option["total_price"], prices)
        ]
    return problems


def check_reasons(state):
    return [
        problem("reasons", f"The reason for {hotel['name']} talks about {topic}, but we have no data on it.", ["hotel_agent"])
        for hotel in state["hotel_results"] for topic in unsupported_topics(hotel)
    ]


CHECKS = [
    check_budget, check_cheaper, check_complete, check_map, check_days, check_arrival,
    check_repeats, check_travel, check_grounding, check_tips, check_reasons,
    check_price_claims,
]


def validator(state):
    problems = []
    for check in CHECKS:
        problems += check(state)
    return {"plan_problems": problems}

# Itinerary agent: writes the day-by-day plan (itinerary_plan) as structured data.
# The LLM only decides which attraction goes into which free time slot.
# Our code does the rest: which slots are free, the clock times and the travel times.

import json
from datetime import datetime, timedelta
from typing import Literal

from langchain_core.tools import ToolException
from pydantic import BaseModel, Field

from app import config
from app.agents.common import call_tool, feedback, trip_dates
from app.llm import ask_llm
from app.safety.sanitizer import flag
from app.safety.validator import tip_fits

PERIODS = {
    "morning": ("09:30", "12:00"),
    "afternoon": ("14:00", "17:00"),
    "evening": ("18:30", "21:00"),
}
# Passport control, baggage and the way to the hotel.
TIME_AFTER_LANDING = timedelta(hours=2)
# Most airlines want you at the airport 3 hours before an international flight.
TIME_BEFORE_TAKEOFF = timedelta(hours=3)

CATEGORIES = ["sightseeing", "museum", "park", "beach", "shopping"]
# Real mode can find many places, and every place costs a travel time request.
MAX_PER_CATEGORY = 3


class Visit(BaseModel):
    day: int = Field(description="Day number, starting at 1")
    period: Literal["morning", "afternoon", "evening"]
    attraction: int = Field(description="The number of the attraction")
    note: str = Field(description="One short tip for this visit")


class Itinerary(BaseModel):
    visits: list[Visit]


def free_periods(day, flight):
    """Return the parts of this day that the traveller can use for sightseeing."""
    free = []
    for period, (start, end) in PERIODS.items():
        starts = datetime.fromisoformat(f"{day} {start}")
        ends = datetime.fromisoformat(f"{day} {end}")
        if flight:
            arrival = datetime.fromisoformat(flight["outbound"]["arrival"])
            departure = datetime.fromisoformat(flight["return"]["departure"])
            if starts < arrival + TIME_AFTER_LANDING or ends > departure - TIME_BEFORE_TAKEOFF:
                continue
        free.append(period)
    return free


def keep_valid_visits(visits, free, attractions):
    """Drop visits that cannot happen. Returns {(day, period): visit}."""
    kept = {}
    used = set()
    for visit in visits:
        slot = (visit.day, visit.period)
        slot_is_free = visit.period in free.get(visit.day, []) and slot not in kept
        is_new_place = visit.attraction in attractions and visit.attraction not in used
        if slot_is_free and is_new_place:
            kept[slot] = visit
            used.add(visit.attraction)
    return kept


def position(place):
    """The coordinates if we have them. A map may not know the name of a real hotel."""
    if place.get("latitude") is None or place.get("longitude") is None:
        return place["name"]
    return f"{place['latitude']},{place['longitude']}"


async def minutes_between(tools, flags, start, end):
    """Travel time in minutes, or None. One unknown travel time must not stop the whole trip."""
    try:
        travel = await call_tool(tools, flags, "travel_time", place_a=position(start), place_b=position(end))
    except ToolException:
        flags.append(flag("travel_time", f"no travel time to {end['name']}"))
        return None
    return travel["minutes"]


async def find_places(tools, flags, city, hotel):
    """Return ({number: attraction}, map_failed, mock). Each place has its travel time from the hotel."""
    places, map_failed, mock = [], False, False
    for category in CATEGORIES:
        try:
            found = await call_tool(tools, flags, "find_attractions", city=city, category=category)
        except ToolException:
            # The free map servers are often busy. Flights, hotels and prices are still useful.
            # We stop asking: every try can take more than a minute.
            map_failed = True
            break
        places += found["attractions"][:MAX_PER_CATEGORY]
        # With MOCK_MODE everything is sample data, so a note about the places alone would be wrong.
        mock = found.get("source") == "mock data" and not config.MOCK_MODE
    for place in places:
        if hotel:
            place["minutes_from_hotel"] = await minutes_between(tools, flags, hotel, place)
    return {number: place for number, place in enumerate(places, start=1)}, map_failed, mock


async def itinerary_agent(state, tools):
    trip = state["trip_constraints"]
    flight = state["flight_results"][0] if state["flight_results"] else None
    hotel = state["hotel_results"][0] if state["hotel_results"] else None

    first_day, _ = trip_dates(trip)
    dates = {number: first_day + timedelta(days=number - 1) for number in range(1, trip["days"] + 1)}
    free = {number: free_periods(day, flight) for number, day in dates.items()}
    flags = []
    attractions, map_failed, mock = await find_places(tools, flags, trip["destination"], hotel)

    kept, llm_calls = {}, []
    if attractions and any(free.values()):  # Otherwise there is nothing to plan.
        prompt = (
            f"Plan the sightseeing for a trip to {trip['destination']}.\n"
            f"The user's request: {state['user_query']}\n"
            f"Free periods per day: {json.dumps(free)}\n"
            f"Weather: {json.dumps(state['weather_info'])}\n"
            f"Attractions (the coordinates show which ones are close together):\n{json.dumps(attractions)}\n"
            f"Rules: at most one attraction per free period. Use every attraction at most once. "
            f"Put places that are close together on the same day. Outdoor places fit better in "
            f"dry weather and outside the midday heat. Leave a period empty if nothing fits."
            f"{feedback(state, 'itinerary_agent')}"
        )
        answer, llm_call = await ask_llm("itinerary_agent", Itinerary, prompt)
        kept = keep_valid_visits(answer.visits, free, attractions)
        llm_calls = [llm_call]

    plan = []
    for number, day in dates.items():
        slots = []
        previous_place = hotel  # Every day starts at the hotel.
        for period in free[number]:
            visit = kept.get((number, period))
            if not visit:
                continue
            place = attractions[visit.attraction]
            minutes = None
            if previous_place:
                minutes = await minutes_between(tools, flags, previous_place, place)
            start, end = PERIODS[period]
            slots.append({
                "period": period, "start": start, "end": end,
                "place": place["name"], "category": place["category"],
                "travel_minutes": minutes,
                # The LLM sometimes writes "visit early" for an evening visit. Leaving
                # out such a tip is free. Planning again for it would cost requests.
                "note": visit.note if tip_fits(visit.note, period) else "",
            })
            previous_place = place
        plan.append({"day": number, "date": str(day), "slots": slots})

    return {
        "itinerary_plan": plan,
        "map_failed": map_failed,
        "mock_attractions": mock,
        "found_places": [place["name"] for place in attractions.values()],
        "security_flags": flags,
        "llm_calls": llm_calls,
    }

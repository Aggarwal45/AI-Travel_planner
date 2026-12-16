# Describes the data that moves through the graph.
# TravelState is the shared "whiteboard" every node can read and write.
# TripConstraints is the exact shape of the answer we want from the LLM.

import operator
from typing import Annotated, TypedDict

from pydantic import BaseModel, Field


class TripConstraints(BaseModel):
    """Trip details found in the user's request."""

    # "| None" lets the LLM say "the user did not mention this".
    # Without it, the LLM would be pushed to make something up.
    origin: str | None = Field(description="City the trip starts from, or null if not mentioned")
    destination: str | None = Field(description="City or country to visit, or null if not mentioned")
    start_date: str | None = Field(description="First day as YYYY-MM-DD, or null if not mentioned")
    days: int | None = Field(description="Length of the trip in days, or null if not mentioned")
    adults: int | None = Field(description="Number of adults, or null if not mentioned")
    budget: float | None = Field(description="Total budget as a number, or null if not mentioned")
    currency: str | None = Field(description="3-letter currency code such as INR, or null if not mentioned")
    # A list, because every wish gets its own review search. As one text, the real LLM
    # wrote a sentence without commas, and the search could not tell the wishes apart.
    needs: list[str] = Field(
        description="What the user wants from the hotel: one short English wish per item, "
        "e.g. ['quiet room', 'close to the metro', 'good for families']. Empty list if not mentioned"
    )


# total=False means keys can be missing: the state starts almost empty
# and each node fills in its part.
class TravelState(TypedDict, total=False):
    user_query: str
    user_details: dict  # only what the user said, without our assumptions
    human_feedback: str | None  # a change the user just asked for, not handled yet
    wanted_changes: list  # all changes the user asked for, handled, oldest first
    price_limits: dict  # {agent: price}, when the user asked for something cheaper than that
    blocked_reason: str | None  # None = the input guardrail let the request pass
    trip_constraints: dict
    assumptions: list  # what we filled in because the user did not say it
    selected_agents: list  # the agents the supervisor chose
    whole_trip: bool  # True = also make a budget and a day-by-day plan
    reasoning: str  # why it chose them
    plan_attempts: int  # how often the supervisor has planned this request
    # What the tools returned. The validator compares the plan with it, and we
    # use it again when we plan a second time.
    found_flights: list
    found_hotels: list
    found_places: list
    map_failed: bool  # True = the map did not answer, so places are missing
    mock_attractions: bool  # True = only the sightseeing places are sample data

    flight_results: list
    hotel_results: list
    weather_info: dict
    budget_analysis: dict  # costs, total, within budget or not
    itinerary_plan: list  # one entry per day, each with time slots
    plan_problems: list  # what the validator found, empty = the plan is fine
    final_text: str  # what the user sees, after the output guardrail

    # Several agents write this key at the same time. operator.add is the
    # "reducer": it tells LangGraph to join the lists instead of replacing them.
    llm_calls: Annotated[list, operator.add]
    security_flags: Annotated[list, operator.add]

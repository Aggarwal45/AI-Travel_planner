# Describes the data that moves through the graph.
# TravelState is the shared "whiteboard" every node can read and write.
# TripConstraints is the exact shape of the answer we want from the LLM.

from typing import TypedDict

from pydantic import BaseModel, Field


class TripConstraints(BaseModel):
    """Trip details found in the user's request."""

    # "| None" lets the LLM say "the user did not mention this".
    # Without it, the LLM would be pushed to make something up.
    destination: str | None = Field(description="City or country to visit, or null if not mentioned")
    days: int | None = Field(description="Length of the trip in days, or null if not mentioned")
    budget: float | None = Field(description="Total budget as a number, or null if not mentioned")
    currency: str | None = Field(description="3-letter currency code such as INR, or null if not mentioned")


# total=False means keys can be missing: the state starts almost empty
# and each node fills in its part.
class TravelState(TypedDict, total=False):
    user_query: str
    trip_constraints: dict

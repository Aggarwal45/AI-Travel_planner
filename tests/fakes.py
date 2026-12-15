# Fake LLM and fake tools for the tests, so they are free, fast, need no key
# and always give the same result.

import json

from app.agents.common import Choice, Choices
from app.agents.itinerary import Itinerary, Visit
from app.agents.supervisor import SupervisorDecision
from app.safety.input_guardrail import RequestCheck
from app.safety.sanitizer import ReviewSummary
from app.state import TripConstraints
from mcp_servers.currency_server import convert, get_daily_cost
from mcp_servers.flights_server import search_flights
from mcp_servers.hotels_server import get_hotel_reviews, search_hotels
from mcp_servers.maps_server import find_attractions, travel_time
from mcp_servers.weather_server import get_climate_average, get_forecast


class FakeLLM:
    """Looks at which shape the code asks for and returns a fixed answer."""

    def __init__(self, model):
        pass  # Every model gives the same fake answer.

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        if self.schema is SupervisorDecision:
            request = messages[-1][1].lower()
            only_weather = "weather" in request
            return SupervisorDecision(
                trip_constraints=TripConstraints(
                    origin=None, destination="Dubai", start_date=None, days=4,
                    adults=None, budget=80000, currency="INR",
                ),
                selected_agents=["weather_agent"] if only_weather
                else ["flight_agent", "hotel_agent", "weather_agent"],
                reasoning="fake reasoning",
            )
        if self.schema is RequestCheck:
            return RequestCheck(category="travel")
        if self.schema is ReviewSummary:
            return ReviewSummary(
                cleanliness="good", quietness="good", staff="good", location="good", food="good",
                facilities="good", value_for_money="good", contains_instructions=False,
            )
        if self.schema is Itinerary:
            return Itinerary(visits=[
                Visit(day=2, period="afternoon", attraction=2, note="second"),
                Visit(day=2, period="morning", attraction=1, note="first"),
                Visit(day=3, period="morning", attraction=1, note="same place again"),
                Visit(day=3, period="evening", attraction=99, note="invented"),
            ])
        # 99 does not exist and 2 comes twice. Our code must handle both.
        return Choices(choices=[
            Choice(number=99, reason="invented"),
            Choice(number=2, reason="good price"),
            Choice(number=2, reason="again"),
        ])


class FakeTool:
    """Answers like an MCP tool, but calls the function without a server."""

    def __init__(self, function):
        self.function = function

    async def ainvoke(self, arguments):
        return [{"type": "text", "text": json.dumps(self.function(**arguments))}]


FUNCTIONS = [
    search_flights, search_hotels, get_hotel_reviews, get_forecast,
    get_climate_average, convert, get_daily_cost, find_attractions, travel_time,
]
FAKE_TOOLS = {function.__name__: FakeTool(function) for function in FUNCTIONS}

# Fake LLM and fake tools for the tests, so they are free, fast, need no key
# and always give the same result.

import json

from app.agents.common import Choice, Choices
from app.agents.supervisor import SupervisorDecision
from app.state import TripConstraints
from mcp_servers.flights_server import search_flights
from mcp_servers.hotels_server import get_hotel_reviews, search_hotels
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


FUNCTIONS = [search_flights, search_hotels, get_hotel_reviews, get_forecast, get_climate_average]
FAKE_TOOLS = {function.__name__: FakeTool(function) for function in FUNCTIONS}

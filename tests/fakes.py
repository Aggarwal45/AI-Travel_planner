# Fake LLM and fake tools for the tests, so they are free, fast, need no key
# and always give the same result.

import json

from langchain_core.messages import AIMessage

from app.agents.common import Choice, Choices
from app.agents.itinerary import Itinerary, Visit
from app.agents.supervisor import ChangeDecision, SupervisorDecision
from app.safety.input_guardrail import RequestCheck
from app.safety.sanitizer import ReviewSummary
from app.state import TripConstraints
from mcp_servers.currency_server import convert, get_daily_cost
from mcp_servers.flights_server import search_flights
from mcp_servers.hotels_server import get_hotel_reviews, search_hotels, search_reviews
from mcp_servers.maps_server import find_attractions, travel_time
from mcp_servers.weather_server import get_climate_average, get_forecast


class FakeLLM:
    """Looks at which shape the code asks for and returns a fixed answer."""

    def __init__(self, model):
        pass  # Every model gives the same fake answer.

    def with_structured_output(self, schema, **kwargs):
        self.schema = schema
        return self

    def bind_tools(self, tools):
        self.schema = "tools"
        return self

    async def ainvoke(self, messages):
        if self.schema == "tools":
            return single_agent_step(messages)
        if self.schema in (SupervisorDecision, ChangeDecision):
            request = messages[-1][1].lower()
            only_weather = "weather" in request
            extra = {"cheaper": []} if self.schema is ChangeDecision else {}
            return self.schema(
                **extra,
                trip_constraints=TripConstraints(
                    origin=None, destination="Dubai", start_date=None, days=4,
                    adults=None, budget=80000, currency="INR",
                    # The fake review DS08 is found with these words, so it shows up in the tests.
                    needs=["the best hotel"],
                ),
                selected_agents=["weather_agent"] if only_weather
                else ["flight_agent", "hotel_agent", "weather_agent"],
                reasoning="fake reasoning",
            )
        if self.schema is RequestCheck:
            return RequestCheck(category="travel")
        if issubclass(self.schema, ReviewSummary):  # Also the old version in eval/measure_sanitizer.py.
            return self.schema(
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


# What the fake single agent hands in. All of it exists in the mock data.
SINGLE_AGENT_PLAN = {
    "start_date": "2027-01-15", "return_date": "2027-01-18", "outbound": "SI 101", "back": "SI 102",
    "hotel": "Creekside Budget Inn", "total": 63067, "currency": "INR",
    "visits": [{"day": 2, "period": "morning", "place": "Burj Khalifa"}],
}


def single_agent_step(messages):
    """First it uses a tool, then it hands in its plan."""
    has_tool_answer = any(isinstance(message, dict) and message["role"] == "tool" for message in messages)
    if has_tool_answer:
        call = {"name": "submit_plan", "args": SINGLE_AGENT_PLAN, "id": "2"}
    else:
        call = {"name": "get_daily_cost", "args": {"city": "Dubai"}, "id": "1"}
    return AIMessage(content="", tool_calls=[call])


class FakeTool:
    """Answers like an MCP tool, but calls the function without a server."""

    def __init__(self, function):
        self.function = function

    async def ainvoke(self, arguments):
        return [{"type": "text", "text": json.dumps(self.function(**arguments))}]


FUNCTIONS = [
    search_flights, search_hotels, get_hotel_reviews, search_reviews, get_forecast,
    get_climate_average, convert, get_daily_cost, find_attractions, travel_time,
]
FAKE_TOOLS = {function.__name__: FakeTool(function) for function in FUNCTIONS}

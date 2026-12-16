# Weather agent: gets the forecast, or the typical weather if the trip is too
# far away. Reads trip_constraints, writes weather_info.
# It does not use the LLM: there is nothing to judge, only data to fetch.

from datetime import timedelta

from app import config
from app.agents.common import call_tool, trip_dates

# The weather tool has no forecast after this many days from today.
FORECAST_DAYS = 15


async def weather_agent(state, tools):
    trip = state["trip_constraints"]
    first_day, last_day = trip_dates(trip)
    flags = []

    if last_day > config.today() + timedelta(days=FORECAST_DAYS):
        climate = await call_tool(
            tools, flags, "get_climate_average", city=trip["destination"], month=first_day.month
        )
        return {"weather_info": climate, "security_flags": flags}

    days = []
    for number in range(trip["days"]):
        day = first_day + timedelta(days=number)
        days.append(await call_tool(tools, flags, "get_forecast", city=trip["destination"], date=str(day)))
    weather = {"type": "forecast", "city": trip["destination"], "days": days}
    return {"weather_info": weather, "security_flags": flags}

# Weather agent: gets the forecast, or the typical weather if the trip is too
# far away. Reads trip_constraints, writes weather_info.
# It does not use the LLM: there is nothing to judge, only data to fetch.

from datetime import date, timedelta

from app.agents.common import call_tool, trip_dates

# The weather tool has no forecast after this many days from today.
FORECAST_DAYS = 15


async def weather_agent(state, tools):
    trip = state["trip_constraints"]
    first_day, last_day = trip_dates(trip)

    if last_day > date.today() + timedelta(days=FORECAST_DAYS):
        climate = await call_tool(
            tools, "get_climate_average", city=trip["destination"], month=first_day.month
        )
        return {"weather_info": climate}

    days = []
    for number in range(trip["days"]):
        day = first_day + timedelta(days=number)
        days.append(await call_tool(tools, "get_forecast", city=trip["destination"], date=str(day)))
    return {"weather_info": {"type": "forecast", "city": trip["destination"], "days": days}}

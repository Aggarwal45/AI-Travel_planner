# Prints the result of a run in the terminal. Phase 7 adds a web page instead.


def print_flights(flights):
    print("\nFlights:")
    if not flights:
        print("  No flights found.")
    for option in flights:
        print(f"  INR {option['total_price']} there and back ({', '.join(option['strengths'])}). {option['reason']}")
        for way in ["outbound", "return"]:
            flight = option[way]
            print(f"    {way:<8} {flight['airline']} {flight['flight_number']}, {flight['departure']} -> {flight['arrival']}")


def print_hotels(hotels):
    print("\nHotels:")
    if not hotels:
        print("  No hotels found.")
    for hotel in hotels:
        print(f"  {hotel['name']}, rating {hotel['rating']}, INR {hotel['total_price']} per room. {hotel['reason']}")


def print_budget(budget):
    currency = budget["currency"]
    print(f"\nBudget (first flight and first hotel, {budget['rooms']} room(s)):")
    for name, cost in budget["costs"].items():
        print(f"  {name}: {currency} {cost:,.0f}")
    daily = budget["daily_cost"]
    print(f"    (daily costs: {daily['amount']} {daily['currency']} per adult per day, {daily['source']})")
    print(f"  Total: {currency} {budget['total']:,.0f}")

    if budget["missing"]:
        print(f"  Not included, because we found none: {', '.join(budget['missing'])}")
    if budget["within_budget"] is True:
        print(f"  Within your budget of {currency} {budget['budget']:,.0f}")
    if budget["within_budget"] is False:
        print(f"  Over your budget of {currency} {budget['budget']:,.0f}")
    for tip in budget["savings"]:
        print(f"  Save {currency} {tip['saves']:,.0f}: {tip['change']}")


def print_itinerary(plan):
    print("\nDay by day:")
    for day in plan:
        print(f"  Day {day['day']} ({day['date']})")
        if not day["slots"]:
            print("    Free, or travelling")
        for slot in day["slots"]:
            travel = f", {slot['travel_minutes']} min to get there" if slot["travel_minutes"] is not None else ""
            print(f"    {slot['start']}-{slot['end']} {slot['place']}{travel}. {slot['note']}")


def print_summary(state):
    if not state["selected_agents"]:
        print(f"\nNone of my agents can help with this request. {state['reasoning']}")
        return

    trip = state["trip_constraints"]
    print(f"\nTrip: {trip['days']} days in {trip['destination']}, from {trip['start_date']}")
    if state["assumptions"]:
        print(f"You did not say, so I assumed: {', '.join(state['assumptions'])}")
    print(f"Agents: {', '.join(state['selected_agents'])}. {state['reasoning']}")

    # An agent that did not run wrote nothing, so its key is missing.
    if "flight_results" in state:
        print_flights(state["flight_results"])
    if "hotel_results" in state:
        print_hotels(state["hotel_results"])
    if "weather_info" in state:
        print(f"\nWeather: {state['weather_info']}")
    if "budget_analysis" in state:
        print_budget(state["budget_analysis"])
    if "itinerary_plan" in state:
        print_itinerary(state["itinerary_plan"])

    print("\nLLM calls:")
    for call in state["llm_calls"]:
        # source is llm, cache or recording. Only llm uses one of our daily requests.
        print(f"  {call['agent']} ({call['model']}): {call['seconds']}s from {call['source']}")

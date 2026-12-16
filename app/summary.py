# Turns the result of a run into text. Phase 7 adds a web page.
# render_plan is what the user sees. render_run_info is for us.

from app.tracking import cost_lines

MOCK_NOTE = "MOCK DATA: the sightseeing places are sample data, not from the live map. Flights, hotels, reviews, weather and travel times are real."
PRICE_NOTE = "    Reason left out: it did not fit the real prices"


def flight_lines(flights):
    lines = ["", "Flights:"]
    if not flights:
        lines.append("  No flights found.")
    for option in flights:
        strengths = ", ".join(option["strengths"])
        lines.append(f"  INR {option['total_price']} there and back ({strengths}). {option['reason']}".rstrip())
        if option.get("wrong_price_claim"):
            lines.append(PRICE_NOTE)
        for way in ["outbound", "return"]:
            flight = option[way]
            lines.append(f"    {way:<8} {flight['airline']} {flight['flight_number']}, {flight['departure']} -> {flight['arrival']}")
    return lines


def hotel_lines(hotels):
    lines = ["", "Hotels:"]
    if not hotels:
        lines.append("  No hotels found.")
    for hotel in hotels:
        lines.append(f"  {hotel['name']}, rating {hotel['rating']}, INR {hotel['total_price']} per room. {hotel['reason']}".rstrip())
        if hotel.get("wrong_price_claim"):
            lines.append(PRICE_NOTE)
        if hotel.get("unsupported_topics"):
            lines.append(f"    Reason left out: we have no data about {', '.join(hotel['unsupported_topics'])}")
        if hotel.get("review_ids"):
            lines.append(f"    Based on guest reviews {', '.join(hotel['review_ids'])}")
    return lines


def budget_lines(budget):
    currency, daily = budget["currency"], budget["daily_cost"]
    lines = ["", f"Budget (first flight and first hotel, {budget['rooms']} room(s)):"]
    for name, cost in budget["costs"].items():
        lines.append(f"  {name}: {currency} {cost:,.0f}")
    lines.append(f"    (daily costs: {daily['amount']} {daily['currency']} per adult per day, {daily['source']})")
    lines.append(f"  Total: {currency} {budget['total']:,.0f}")

    if budget["missing"]:
        lines.append(f"  Not included, because we found none: {', '.join(budget['missing'])}")
    if budget["within_budget"] is True:
        lines.append(f"  Within your budget of {currency} {budget['budget']:,.0f}")
    if budget["within_budget"] is False:
        lines.append(f"  Over your budget of {currency} {budget['budget']:,.0f}")
        for tip in budget["savings"]:
            lines.append(f"  Save {currency} {tip['saves']:,.0f}: {tip['change']}")
    return lines


def itinerary_lines(plan):
    lines = ["", "Day by day:"]
    for day in plan:
        lines.append(f"  Day {day['day']} ({day['date']})")
        if not day["slots"]:
            lines.append("    Free, or travelling")
        for slot in day["slots"]:
            travel = f", {slot['travel_minutes']} min to get there" if slot["travel_minutes"] is not None else ""
            lines.append(f"    {slot['start']}-{slot['end']} {slot['place']}{travel}. {slot['note']}".rstrip())
    return lines


def render_plan(state):
    if not state["selected_agents"] and not state["whole_trip"]:
        return f"None of my agents can help with this request. {state['reasoning']}"

    trip = state["trip_constraints"]
    lines = [f"Trip: {trip['days']} days in {trip['destination']}, from {trip['start_date']}"]
    if state["assumptions"]:
        lines.append(f"You did not say, so I assumed: {', '.join(state['assumptions'])}")

    # An agent that did not run wrote nothing, so its key is missing.
    if "flight_results" in state:
        lines += flight_lines(state["flight_results"])
    if "hotel_results" in state:
        lines += hotel_lines(state["hotel_results"])
    if "weather_info" in state:
        lines += ["", f"Weather: {state['weather_info']}"]
    if "budget_analysis" in state:
        lines += budget_lines(state["budget_analysis"])
    if "itinerary_plan" in state:
        if state.get("mock_attractions"):
            lines += ["", MOCK_NOTE]
        lines += itinerary_lines(state["itinerary_plan"])

    # We show a plan that failed a check, but never without saying so.
    if state.get("plan_problems"):
        lines += ["", "Please note, this plan has problems I could not fix:"]
        lines += [f"  - {problem['message']}" for problem in state["plan_problems"]]
    return "\n".join(lines)


def render_run_info(state):
    """What happened inside: the supervisor's reasoning, safety flags and LLM calls."""
    lines = []
    if "reasoning" in state:
        lines.append(f"Supervisor: {state['reasoning']} (planned {state['plan_attempts']} time(s))")
    if state.get("security_flags"):
        lines.append("Security flags:")
        lines += [f"  {flag['source']}: {flag['problem']}" for flag in state["security_flags"]]
    lines.append("LLM calls:" if state.get("llm_calls") else "LLM calls: none")
    for call in state.get("llm_calls", []):
        # source is llm, cache or recording. Only llm uses one of our daily requests.
        # A retry is one more request, so we always show it.
        retries = f", {call['retries']} retry after json_validate_failed" if call["retries"] else ""
        lines.append(f"  {call['agent']} ({call['model']}): {call['seconds']}s from {call['source']}{retries}")
    if state.get("llm_calls"):
        lines += cost_lines(state["llm_calls"])
    return "\n".join(lines)

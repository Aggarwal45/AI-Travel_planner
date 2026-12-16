# The web page: type a trip, read the plan, approve it or ask for a change.
# It only shows things and calls the API (app/api.py). It knows nothing about agents.
# Start it with: streamlit run ui/streamlit_app.py      (the API must run too)

import os

import httpx
import streamlit as st

# Only demo/streamlit_demo.py sets DEMO, when it runs this file. It is different for every visitor.
DEMO = globals().get("DEMO") or {}
API_URL = DEMO.get("api_url") or os.getenv("API_URL", "http://127.0.0.1:8000")
RECORDED_REQUEST = DEMO.get("recorded_request", "")  # The one request that a recording can answer.


def call_api(method, path, body=None):
    """Call the API and remember the trip or the error for the page."""
    st.session_state.error = None
    try:
        # With real web services a plan can take some minutes.
        response = httpx.request(method, f"{API_URL}{path}", json=body, headers=DEMO.get("headers"), timeout=600)
        answer = response.json()
    except (httpx.RequestError, ValueError):
        st.session_state.error = "I cannot reach the API. Start it with: python -m app.api"
        return
    if response.is_success:
        st.session_state.trip = answer
        return
    detail = answer.get("detail")
    if isinstance(detail, dict):
        st.session_state.error = detail["message"]
        # The trip is saved, so the page can offer to continue it.
        # 503 = a service failed, 429 = the limit of the AI provider is reached.
        st.session_state.stopped = detail["thread_id"] if response.status_code in (429, 503) else None
    else:
        st.session_state.error = "The API did not accept this input."


def show_plan(trip):
    """Names and tips come from the web or the LLM, so we never show them with st.markdown or
    st.write: those would turn hidden Markdown into links or pictures. st.text shows plain text."""
    if trip["mock_attractions"]:
        st.warning("MOCK DATA: the sightseeing places are sample data, not from the live map. Flights, hotels, reviews, weather and travel times are real.")
    if trip.get("mock_note"):  # Only in the live version of the demo.
        st.warning(trip["mock_note"])
    if "trips_left" in trip:
        st.caption(f"Live trips left in this session: {trip['trips_left']}")
    budget = trip["budget"]
    if budget:
        total, limit, people = st.columns(3)
        total.metric("Total", f"{budget['currency']} {budget['total']:,.0f}")
        limit.metric("Your budget", f"{budget['currency']} {budget['budget']:,.0f}" if budget["budget"] else "not given")
        people.metric("Rooms", budget["rooms"])
    # Always visible: nobody should approve a hotel they have not seen.
    for hotel in trip["hotel"]:
        st.text(f"Hotel: {hotel['name']}, rating {hotel['rating']}, INR {hotel['total_price']:,.0f} per room")
    for flight in trip["flight"]:
        for title, way in [("Flight there", flight["outbound"]), ("Flight back", flight["return"])]:
            st.text(f"{title}: {way['airline']} {way['flight_number']}, {way['departure']} to {way['arrival']}")
    for message in trip["problems"]:
        st.text(f"Please note: {message}")
    for day in trip["itinerary"] or []:
        st.subheader(f"Day {day['day']}, {day['date']}")
        for slot in day["slots"]:
            minutes = slot["travel_minutes"]
            travel = f"{minutes} min to get there" if minutes is not None else "travel time unknown"
            st.text(f"{slot['start']}-{slot['end']}  {slot['place']} ({travel})\n{slot['note']}")
        if not day["slots"]:
            st.text("Free, or travelling")
    with st.expander("Flights, hotels and all details", expanded=not trip["itinerary"]):
        st.text(trip["text"])
    if trip["llm_requests"]:
        cost = "unknown" if trip["llm_cost_usd"] is None else f"{trip['llm_cost_usd']:.4f} US dollars"
        st.caption(f"AI use: {trip['llm_requests']} requests, {trip['llm_tokens']:,} tokens, list price: {cost}")
    if trip["security_flags"]:
        with st.expander(f"Security: {len(trip['security_flags'])} suspicious thing(s) found and kept out"):
            for flag in trip["security_flags"]:
                st.text(f"{flag['source']}: {flag['problem']}")


def show_review(trip):
    if trip["refused"]:
        st.text(f"Your change was refused: {trip['refused']}")
    review = f"/plan/{trip['thread_id']}/review"
    if st.button("Approve", type="primary"):
        call_api("POST", review, {"action": "approve"})
        st.rerun()
    if RECORDED_REQUEST:
        st.caption("With a key you can also ask for a change here. A recording has no answer to that.")
        return
    # A form sends the text only when the button is pressed. clear_on_submit: not twice.
    with st.form("change", clear_on_submit=True):
        feedback = st.text_input("Or say what to change", placeholder="a cheaper hotel, and no shopping")
        if st.form_submit_button("Request changes"):
            with st.spinner("Planning again..."):
                call_api("POST", review, {"action": "request_changes", "feedback": feedback})
            st.rerun()


if not DEMO:  # The demo has its own title and notes.
    st.set_page_config(page_title="Travel Planner")
    st.title("Travel Planner")

with st.form("request"):
    if RECORDED_REQUEST:
        request = RECORDED_REQUEST
        st.text(f"The recorded request:\n{request}")
    else:
        request = st.text_area("Where do you want to go?", placeholder="Plan 4 days in Dubai, budget 80000 INR")
    if st.form_submit_button("Plan my trip") and request.strip():
        st.session_state.trip = None
        st.session_state.stopped = None
        with st.spinner("Searching flights, hotels and weather, then planning the days..."):
            call_api("POST", "/plan", {"request": request})

if not DEMO:  # The demo has no database, so it keeps no trips.
    with st.sidebar, st.form("open"):
        thread_id = st.text_input("Open a saved trip", placeholder="trip id")
        if st.form_submit_button("Open") and thread_id.strip():
            call_api("GET", f"/plan/{thread_id.strip()}")

if st.session_state.get("error"):
    # st.error would show Markdown, and a reason can contain text that is not ours. So it is st.text.
    st.error("This did not work. The reason:")
    st.text(st.session_state.error)
stopped = st.session_state.get("stopped")
trip = st.session_state.get("trip")
if trip and trip["status"] == "stopped":
    stopped = trip["thread_id"]
if stopped and st.button("Try again from where it stopped"):
    st.session_state.stopped = None
    with st.spinner("Continuing..."):
        call_api("POST", f"/plan/{stopped}/continue")
    st.rerun()

if trip and trip["status"] != "stopped":
    st.caption(f"Trip id: {trip['thread_id']}")
    if trip["status"] == "blocked":
        st.text(trip["text"])
    else:
        st.header("Your plan" if trip["status"] == "finished" else "Please check this plan")
        show_plan(trip)
    if trip["status"] == "waiting_for_review":
        show_review(trip)
    elif trip["status"] == "finished" and trip["itinerary"]:
        st.success("Approved. Nothing is booked, this is only a plan.")

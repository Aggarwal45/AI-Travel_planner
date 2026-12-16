# The public demo for Streamlit Cloud. The visitor chooses: the recorded trip (no key), or
# live trips with an own Groq key. It starts the API (demo/api_program.py) and then runs the
# normal page, ui/streamlit_app.py.
# Try it with: streamlit run demo/streamlit_demo.py --server.address 127.0.0.1

import json
import re
import runpy
import secrets

import streamlit as st
from api_program import ROOT, is_broken, start_api, stop_api

FULL_VERSION = "[Docker Compose](https://github.com/Aggarwal45/AI-Travel_planner#run-it-with-docker)"
RECORDED, LIVE = "Recorded demo (no key needed)", "Live, with your own Groq key"


# cache_resource: all visitors share one API. The first one waits until it has started.
@st.cache_resource(show_spinner="Starting the demo. The first time, this can take a minute or two...")
def shared_api():
    return start_api()


def clear_trip():
    st.session_state.trip = st.session_state.stopped = st.session_state.error = None


def forget_key():
    st.session_state.groq_key = ""
    clear_trip()


def show_recorded_note(date):
    st.info(
        f"**This is a recorded demo.** The answers of the AI were recorded on {date} and are played back. "
        "Flights, hotels, reviews and places are mock data, nothing is real or can be booked. "
        "The other steps run live: the agents, the tools, the budget and the safety checks.\n\n"
        f"The full version has 8 containers and runs with {FULL_VERSION}."
    )


def show_live_note():
    st.info(
        "**This plans your own trip** to Dubai, Goa, Paris or Singapore, from Delhi or Mumbai. "
        "Real: the answers of the AI, the weather and the exchange rates. "
        "**Mock data:** flights, hotels, reviews and places. Travel times are estimates. Nothing can be booked.\n\n"
        "**Limits:** 3 trips per session, and a change counts as a trip. Groq's free plan has its own limits per "
        "minute and per day. One trip needs about 9 requests, so a plan can take a minute or more. "
        "Trips are only in memory: if you reload the page, they are gone.\n\n"
        f"The full version has 8 containers and runs with {FULL_VERSION}."
    )


def ask_for_key():
    """The key stays in this session on the server of this page. It is never written to a file."""
    if st.session_state.get("groq_key"):
        st.text("Your key is set for this session. It is not shown.")
        st.button("Forget my key", on_click=forget_key)
        return
    st.markdown(
        "Your key goes through this server to Groq. It is used only for your trips in this session, and never "
        "saved, logged or shown. Still, make a separate key for this demo at "
        "[console.groq.com/keys](https://console.groq.com/keys) and delete it there when you are done."
    )
    # clear_on_submit: the key does not stay in the field.
    with st.form("key", clear_on_submit=True):
        key = st.text_input("Groq API key", type="password", autocomplete="off", placeholder="gsk_...").strip()
        if st.form_submit_button("Use this key"):
            if re.fullmatch(r"gsk_[A-Za-z0-9]{20,200}", key):
                st.session_state.groq_key = key
                st.rerun()
            st.error("This does not look like a Groq API key. It starts with gsk_.")
    st.stop()  # Without a key there is nothing more to show here.


program, url = shared_api()
if program.poll() is not None:  # It stopped, e.g. because the memory was full. Start it again.
    shared_api.clear()
    program, url = shared_api()

st.set_page_config(page_title="Travel Planner")
st.title("Travel Planner")
# A trip belongs to the way it was planned, so we clear it when the visitor changes the way.
live = st.radio("How do you want to try it?", [RECORDED, LIVE], on_change=clear_trip, horizontal=True) == LIVE

# The page reads this. It is in the session and not in a global variable: visitors must not share it.
if "demo_session" not in st.session_state:
    st.session_state.demo_session = secrets.token_hex(16)
demo = {"api_url": url, "headers": {"X-Session": st.session_state.demo_session}, "recorded_request": ""}
if live:
    show_live_note()
    ask_for_key()
    demo["headers"]["X-Groq-Key"] = st.session_state.groq_key
else:
    recording = json.loads((ROOT / "recordings" / "trip.json").read_text(encoding="utf-8"))
    show_recorded_note(recording["recorded_on"])
    demo["recorded_request"] = recording["user_query"]
runpy.run_path(str(ROOT / "ui" / "streamlit_app.py"), init_globals={"DEMO": demo}, run_name="__main__")

# Nobody watches this page, so it must repair itself. Only if one of our own programs has stopped:
# if Groq or the weather service fails, a restart would not help.
if (st.session_state.get("stopped") or program.poll() is not None) and is_broken(program, url):
    if shared_api()[0] is program:  # Otherwise another visitor has already started a new one.
        stop_api(program)
        shared_api.clear()
        shared_api()
    clear_trip()
    st.session_state.error = "A part of this demo had stopped. It runs again now, so please try once more."
    st.rerun()

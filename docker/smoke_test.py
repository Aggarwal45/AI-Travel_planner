# Plans and approves the recorded trip in the running containers. 0 requests.
# The containers must run with LLM_REPLAY=replay. It uses only what Python has itself.
# Run it with: python docker/smoke_test.py      Another port: set API_PORT

import json
import os
import urllib.request
from pathlib import Path

API = f"http://127.0.0.1:{os.getenv('API_PORT', '8000')}"
RECORDING = Path(__file__).parent.parent / "recordings" / "trip.json"


def call(path, body=None):
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(API + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as answer:
        return json.load(answer)


health = call("/health")
# Stop before anything costs a request.
if health["llm_replay"] != "replay" or not health["mock_mode"]:
    raise SystemExit(f"The containers do not run the recording: {health}")

trip = call("/plan", {"request": json.loads(RECORDING.read_text(encoding="utf-8"))["user_query"]})
if trip["status"] != "waiting_for_review" or not trip["itinerary"] or trip["problems"]:
    raise SystemExit(f"No good plan: {trip['status']}, problems: {trip['problems']}")

done = call(f"/plan/{trip['thread_id']}/review", {"action": "approve"})
if done["status"] != "finished":
    raise SystemExit(f"Not finished: {done['status']}")
print(f"The recorded trip works: {trip['budget']['currency']} {trip['budget']['total']:,.0f}, {len(trip['itinerary'])} days")

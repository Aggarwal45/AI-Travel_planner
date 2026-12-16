# Writes the final plan from the approved data only: the first flight and the first hotel,
# not the other options the user saw during the review.
# It uses no LLM: a formatted text needs no request, and code cannot invent a price.
# The output guardrail runs after this, so it checks exactly what the user will see.

from app.summary import render_plan


def final_response(state):
    if not state["whole_trip"]:
        # A single question, e.g. about the weather. There was nothing to approve.
        return {"final_text": render_plan(state)}

    approved = {**state, "flight_results": state["flight_results"][:1], "hotel_results": state["hotel_results"][:1]}
    return {"final_text": f"{render_plan(approved)}\n\nNothing is booked. This is only a plan."}

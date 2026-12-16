# The human in the loop: the graph stops here, shows the plan and waits for an answer.
# The answer is {"action": "approve"} or {"action": "request_changes", "feedback": "..."}.
# app/planner.py sends the answer and starts the graph again.

from langgraph.types import interrupt

from app.safety.output_guardrail import clean_output
from app.summary import render_plan


def human_review(state):
    # The person also reads text from the web here, so it must be clean before they see it.
    plan, _ = clean_output(render_plan(state))

    # interrupt saves the state and stops the graph. When the answer comes, this function
    # runs again FROM THE TOP, and interrupt then returns the answer. So nothing above
    # this line may cost a request or change anything.
    answer = interrupt({"plan": plan, "refused": state["blocked_reason"]})

    # Only the exact word is an approval. Anything else is not.
    if answer["action"] == "approve":
        return {"human_feedback": None, "blocked_reason": None}
    return {"human_feedback": answer["feedback"]}


def approve_by_itself(state):
    """For the evaluation and the recording: there is no person and no memory to wait with."""
    return {"human_feedback": None}

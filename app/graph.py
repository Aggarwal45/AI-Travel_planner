# Builds the LangGraph flow: START -> parse_request -> say_hello -> END.
# This is a toy version with two nodes. Later phases add the real agents here.
# Run it with: python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"

import sys

from langgraph.graph import END, START, StateGraph

from app.llm import get_llm
from app.state import TravelState, TripConstraints

PARSE_PROMPT = """Extract the trip details from the user's request.
Use null for anything the user did not mention. Never guess."""


def parse_request(state: TravelState) -> dict:
    """Node 1: use the LLM to turn the user's sentence into clean data."""
    # strict=True makes the provider follow the TripConstraints shape exactly,
    # so we get a Python object back instead of free text we must decode.
    llm = get_llm().with_structured_output(TripConstraints, method="json_schema", strict=True)
    constraints = llm.invoke([("system", PARSE_PROMPT), ("human", state["user_query"])])

    # Return only the key we changed. LangGraph merges it into the state.
    return {"trip_constraints": constraints.model_dump()}


def say_hello(state: TravelState) -> dict:
    """Node 2: print what we understood. No LLM needed for this."""
    print("Hello! Here is what I understood:")
    for name, value in state["trip_constraints"].items():
        print(f"  {name}: {'not mentioned' if value is None else value}")

    # This node only prints, so it has no changes to write to the state.
    return {}


def build_graph():
    """Connect the nodes with edges and return a graph we can run."""
    builder = StateGraph(TravelState)

    builder.add_node("parse_request", parse_request)
    builder.add_node("say_hello", say_hello)

    builder.add_edge(START, "parse_request")
    builder.add_edge("parse_request", "say_hello")
    builder.add_edge("say_hello", END)

    return builder.compile()


graph = build_graph()


# This part runs only for "python -m app.graph", not when a test imports the file.
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python -m app.graph "Plan 4 days in Dubai, budget 80000 INR"')
        sys.exit(1)

    graph.invoke({"user_query": sys.argv[1]})

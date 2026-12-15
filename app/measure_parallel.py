# Measures how much time we save by running the three agents at the same time.
# It runs only the agents (no supervisor), both ways, 5 times each.
# Run it with: python -m app.measure_parallel
# It makes 50 LLM calls (20 by the agents, 30 by the review sanitizer) and takes a few minutes because of the pauses.

import asyncio
import time
from datetime import date, timedelta
from functools import partial
from statistics import median

from langgraph.graph import END, START, StateGraph

from app import config
from app.graph import AGENTS, SERVERS_NEEDED
from app.llm import get_llm
from app.mcp_client import open_tools
from app.measurement import start_measurement
from app.state import TravelState

ROUNDS = 5
AGENTS_WITH_LLM = ["flight_agent", "hotel_agent", "sanitizer"]  # The weather agent does not use it.
# Free LLM plans limit the tokens per minute, so we rest between the rounds.
PAUSE_SECONDS = 45

TRIP = {
    "origin": "Delhi", "destination": "Dubai",
    "start_date": str(date.today() + timedelta(days=30)),
    "days": 4, "adults": 1, "budget": 80000, "currency": "INR",
}


def build_agents_graph(tools, parallel):
    """The same three agents, connected side by side or in a chain."""
    builder = StateGraph(TravelState)
    previous = START
    for name, agent in AGENTS.items():
        builder.add_node(name, partial(agent, tools=tools))
        builder.add_edge(START if parallel else previous, name)
        previous = name
    if parallel:
        builder.add_edge(list(AGENTS), END)
    else:
        builder.add_edge(previous, END)
    return builder.compile()


async def time_one_run(graph):
    """Return (total seconds, [(agent, seconds its LLM call took)])."""
    started = time.perf_counter()
    state = await graph.ainvoke({"trip_constraints": TRIP})
    total = time.perf_counter() - started
    return total, [(call["agent"], call["seconds"]) for call in state["llm_calls"]]


async def main():
    print(start_measurement(AGENTS_WITH_LLM))
    # If we hit a rate limit, stop with an error. A silent wait and retry
    # would be counted as agent time and spoil the result.
    config.LLM_MAX_RETRIES = 0
    for agent in AGENTS_WITH_LLM:
        # Build the models now, so this half second is not counted either.
        get_llm(config.model_for(agent))

    started = time.perf_counter()
    async with open_tools(SERVERS_NEEDED) as tools:
        startup = time.perf_counter() - started

        # All sessions are open now. Only what happens from here on is agent time.
        graphs = {
            "one by one": build_agents_graph(tools, parallel=False),
            "parallel": build_agents_graph(tools, parallel=True),
        }
        totals = {"one by one": [], "parallel": []}

        for number in range(1, ROUNDS + 1):
            if number > 1:
                await asyncio.sleep(PAUSE_SECONDS)
            # Swap the order every round, so neither way always goes first.
            order = list(graphs) if number % 2 else list(reversed(graphs))
            for way in order:
                total, llm_seconds = await time_one_run(graphs[way])
                totals[way].append(total)
                print(f"Round {number}, {way:<10}: {total:.2f}s  LLM calls: {llm_seconds}")

    print(f"\nMCP startup (not included below): {startup:.1f}s")
    for way, seconds in totals.items():
        print(f"{way:<10}: middle value {median(seconds):.2f}s (from {min(seconds):.2f}s to {max(seconds):.2f}s)")
    saved = median(totals["one by one"]) - median(totals["parallel"])
    print(f"Time saved by running in parallel: {saved:.2f}s")


if __name__ == "__main__":
    asyncio.run(main())

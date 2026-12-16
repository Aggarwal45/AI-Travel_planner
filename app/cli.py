# Plan a trip in the terminal, read the plan, and approve it or ask for changes.
#   python -m app.cli "Plan 4 days in Dubai, budget 80000 INR"
#   python -m app.cli --resume <thread_id>      continue a trip, also after a restart

import sys

import psycopg
from langchain_core.tools import ToolException

from app import config, planner
from app.graph import SERVERS_NEEDED, build_graph
from app.mcp_client import open_tools
from app.memory import open_memory, run
from app.summary import render_run_info
from app.tracing import send_traces


def ask_user(review):
    """Show the plan and return (action, feedback). (None, "") = decide later."""
    print(f"\n{review['plan']}\n")
    if review["refused"]:
        print(f"Your change was refused: {review['refused']}")
    print('Type "approve", or what you want to change, or "later" to stop here.')
    text = ""
    while not text:
        text = input("> ").strip()
    if text.lower() == "later":
        return None, ""
    if text.lower() == "approve":
        return "approve", ""
    return "request_changes", text


async def talk(graph, trip):
    """Show the plan and send the answers until the user approves or stops."""
    while trip["review"]:
        action, feedback = ask_user(trip["review"])
        if action is None:
            print(f"Saved. Continue with: python -m app.cli --resume {trip['thread_id']}")
            return
        if action == "request_changes" and config.LLM_REPLAY == "replay":
            print("A recording has no answer to a change. You can only approve it.")
            continue
        trip = await planner.answer_review(graph, trip["thread_id"], action, feedback)
    print(f"\n{trip['state']['final_text']}\n\n{render_run_info(trip['state'])}")


async def main(arguments):
    resume = arguments[0] == "--resume"
    thread_id = arguments[1] if resume else planner.new_thread_id()
    async with open_memory() as memory, open_tools(SERVERS_NEEDED) as tools:
        graph = build_graph(tools, memory)
        print(f"Trip id: {thread_id}")
        try:
            if resume:
                trip = await planner.carry_on(graph, thread_id)
            else:
                trip = await planner.start(graph, arguments[0], thread_id)
            await talk(graph, trip)
        except (ValueError, RuntimeError, ToolException) as error:
            print(f"Sorry, this did not work. {error}")
        finally:
            send_traces()


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if len(arguments) != (2 if arguments[:1] == ["--resume"] else 1):
        sys.exit('Usage: python -m app.cli "your trip"   or   python -m app.cli --resume <thread_id>')
    if config.LLM_REPLAY == "record":
        sys.exit("To record a trip, use python -m app.graph.")
    try:
        run(main(arguments))
    except psycopg.OperationalError as error:
        sys.exit(f"I cannot reach Postgres. Is the Docker container running? {error}")

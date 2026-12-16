# Helpers shared by the agents: call an MCP tool, work out the trip dates, and
# let the LLM choose the best options from a list.

import asyncio
import json
from datetime import date, timedelta

from anyio import ClosedResourceError
from langchain_core.tools import ToolException
from mcp import McpError
from pydantic import BaseModel, Field

from app.llm import ask_llm
from app.safety.sanitizer import clean_answer
from app.safety.validator import wrong_price_claim

MAX_CHOICES = 3


class ServerGone(ToolException):
    """The tool did not fail, its whole server is not there."""


# Longer than 3 attempts of 30 seconds (mcp_servers/common.py) or 3 map servers of 40 seconds
# (mcp_servers/maps_server.py), so this only stops a tool that hangs.
TOOL_TIMEOUT_SECONDS = 150


async def call_tool(tools, flags, name, **arguments):
    """Call one MCP tool and return its cleaned answer as a dictionary.

    Every agent gets its data through this function, so nothing can skip the
    sanitizer. Anything suspicious is added to the list flags.
    """
    try:
        answer = await asyncio.wait_for(tools[name].ainvoke(arguments), TOOL_TIMEOUT_SECONDS)
    except TimeoutError:
        raise ToolException(f"The tool {name} did not answer in time.") from None
    except (ExceptionGroup, ClosedResourceError, McpError) as error:
        # ExceptionGroup: a container is down, the MCP library puts network errors into a group.
        # The other two: a server that we started ourselves has stopped.
        raise ServerGone(f"The server of the tool {name} cannot be reached.") from error
    # An MCP answer is a list of content blocks. Ours is JSON text in the first one.
    return clean_answer(name, json.loads(answer[0]["text"]), flags)


def feedback(state, agent):
    """Tell an agent why we plan again. Empty when this is the first plan."""
    text = ""
    if state.get("wanted_changes"):
        # All of them: otherwise the second change would undo the first one.
        text += f"\nThe user saw a plan and asked for these changes, the newest last: {json.dumps(state['wanted_changes'])}"
    messages = [p["message"] for p in state.get("plan_problems", []) if agent in p["agents"]]
    if messages:
        text += f"\nThe last plan failed a check, so choose differently: {' '.join(messages)}"
    return text


def only_cheaper(state, agent, options, price_key):
    """If the user asked for something cheaper, keep only the options below the old price."""
    limit = state.get("price_limits", {}).get(agent)
    if limit is None:
        return options
    cheaper = [option for option in options if option[price_key] < limit]
    # If nothing is cheaper, keep the old price and never offer a higher one. The validator tells the user.
    return cheaper or [option for option in options if option[price_key] == limit] or options


def leave_out_wrong_price_claims(best, options):
    """The LLM once called a hotel the cheapest that was not. Leaving out the reason is free,
    planning again would cost requests."""
    prices = [option["total_price"] for option in options]
    for option in best:
        option["wrong_price_claim"] = wrong_price_claim(option["reason"], option["total_price"], prices)
        if option["wrong_price_claim"]:
            option["reason"] = ""


def trip_dates(constraints):
    """Return the first and last day of the trip. A 4 day trip has 3 nights."""
    start = date.fromisoformat(constraints["start_date"])
    return start, start + timedelta(days=constraints["days"] - 1)


class Choice(BaseModel):
    number: int = Field(description="The number of the option")
    reason: str = Field(description="One short sentence that says why this option is good")


class Choices(BaseModel):
    choices: list[Choice] = Field(description="The best options, best one first")


async def choose_best(agent, options, task):
    """Ask the LLM for the best options. Returns (chosen options, llm_calls)."""
    if not options:
        return [], []  # Nothing to choose from, so we save an LLM call.

    # The LLM answers with option NUMBERS only, and we look up the details
    # ourselves. So it cannot change a price or invent a hotel.
    numbered = {number: option for number, option in enumerate(options, start=1)}
    prompt = (
        f"{task}\n"
        f"Choose the best {MAX_CHOICES} options, or fewer if there are not enough.\n"
        f"Options:\n{json.dumps(numbered)}"
    )

    answer, llm_call = await ask_llm(agent, Choices, prompt)

    best = []
    for choice in answer.choices[:MAX_CHOICES]:
        if choice.number in numbered:  # Skip numbers that do not exist.
            # pop removes the option, so it cannot be chosen twice.
            best.append({**numbered.pop(choice.number), "reason": choice.reason})

    return best, [llm_call]

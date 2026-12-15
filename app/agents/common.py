# Helpers shared by the agents: call an MCP tool, work out the trip dates, and
# let the LLM choose the best options from a list.

import json
from datetime import date, timedelta

from pydantic import BaseModel, Field

from app.llm import ask_llm
from app.safety.sanitizer import clean_answer

MAX_CHOICES = 3


async def call_tool(tools, flags, name, **arguments):
    """Call one MCP tool and return its cleaned answer as a dictionary.

    Every agent gets its data through this function, so nothing can skip the
    sanitizer. Anything suspicious is added to the list flags.
    """
    answer = await tools[name].ainvoke(arguments)
    # An MCP answer is a list of content blocks. Ours is JSON text in the first one.
    return clean_answer(name, json.loads(answer[0]["text"]), flags)


def feedback(state, agent):
    """Tell an agent why the last plan failed. Empty when this is the first plan."""
    messages = [p["message"] for p in state.get("plan_problems", []) if agent in p["agents"]]
    if not messages:
        return ""
    return f"\nThe last plan failed a check, so choose differently: {' '.join(messages)}"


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

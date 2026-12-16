# Works out what the LLM calls of a trip cost: tokens, time and money, per agent.
# The numbers come from llm_calls in the state, which app/llm.py fills.

# US dollars for 1 million tokens, from console.groq.com/docs/models on 2026-12-16.
# Groq raised these prices on 2026-12-01, so check them before you quote a number.
# We use the free plan and pay nothing. The price shows what the trip would cost.
PRICES = {
    "openai/gpt-oss-120b": {"input": 0.33, "output": 0.71},
    "openai/gpt-oss-20b": {"input": 0.17, "output": 0.36},
}


def cost_usd(model, input_tokens, output_tokens):
    """The estimated price of one call, or None if we do not know the price of this model."""
    if model not in PRICES:
        return None  # 0 would look as if the model were free.
    price = PRICES[model]
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


def add_up(calls):
    """Add up some llm_calls. Saved replies (cache, recording) used no request and no tokens."""
    real = [call for call in calls if call["source"] == "llm"]
    # .get: trips that were saved before Phase 8 have no tokens.
    costs = [call.get("cost_usd") for call in real]
    return {
        "requests": sum(1 + call["retries"] for call in real),
        "input_tokens": sum(call.get("input_tokens", 0) for call in real),
        "output_tokens": sum(call.get("output_tokens", 0) for call in real),
        "seconds": round(sum(call["seconds"] for call in real), 2),
        # One unknown price makes the sum wrong, so then the sum is unknown too.
        "cost_usd": None if None in costs else round(sum(costs), 6),
    }


def cost_lines(calls):
    """The table at the end of a run: one line per agent, then the total."""
    agents = list(dict.fromkeys(call["agent"] for call in calls))  # Each name once, in order.
    rows = [(agent, add_up([call for call in calls if call["agent"] == agent])) for agent in agents]
    rows.append(("total", add_up(calls)))

    lines = ["", f"{'LLM cost':<18}{'requests':>9}{'tokens in':>11}{'out':>7}{'seconds':>9}{'USD':>10}"]
    for name, row in rows:
        cost = "unknown" if row["cost_usd"] is None else f"{row['cost_usd']:.6f}"
        lines.append(
            f"  {name:<16}{row['requests']:>9}{row['input_tokens']:>11}{row['output_tokens']:>7}"
            f"{row['seconds']:>9.1f}{cost:>10}"
        )
    # Agents run at the same time, so their seconds together are more than the time you wait.
    lines.append("  List prices. On the free plan we pay nothing. Saved replies count as 0.")
    return lines

# Every measurement script calls start_measurement() first.
# It switches the caches, replay and tracing off and returns the header for the results file, so we
# can always see later how a result was made.

from datetime import date

from app import config


def start_measurement(agents):
    """Switch saved replies off and describe this run. agents = the agents that use the LLM."""
    # Saved replies would make timings look faster and hide how answers vary.
    config.LLM_CACHE = False
    config.LLM_REPLAY = "off"
    config.TOOL_CACHE = False
    config.TRACING = False  # Sending traces takes time too.

    lines = [
        f"Date: {date.today()}",
        f"LLM cache: {'on' if config.LLM_CACHE else 'off'}",
        f"LLM replay: {config.LLM_REPLAY}",
        f"Tool cache: {'on' if config.TOOL_CACHE else 'off'}",
        f"Tracing: {'on' if config.TRACING else 'off'}",
        f"Mock data: {'on' if config.MOCK_MODE else 'off'}",
    ]
    # Compare two setups only if every agent has the same model in both.
    for agent in agents:
        lines.append(f"Model of {agent}: {config.model_for(agent)}")
    return "\n".join(lines) + "\n"

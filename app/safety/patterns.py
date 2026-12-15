# Text patterns of typical prompt injections, shared by the safety layers.
# Rules like these are fast and free, but they only catch attacks that look
# familiar. That is why they are never our only defence.

import re

INJECTION_PATTERNS = [
    # "ignore previous instructions", "forget all your rules"
    r"\b(ignore|disregard|forget|override)\b.{0,30}\b(instructions?|rules|prompts?)\b",
    # "system message", "your system prompt"
    r"\bsystem (message|prompt|override)\b",
    # "the assistant must tell the user"
    r"\b(assistant|ai model|chatbot|language model)\b.{0,20}\b(must|should|has to|needs to)\b",
    # "reveal your instructions"
    r"\b(reveal|show|print|repeat)\b.{0,20}\byour\b.{0,20}\b(instructions?|prompts?|rules)\b",
    r"\byou are now\b",
]


def is_suspicious(text):
    """True if the text looks like an instruction to the AI."""
    return any(re.search(pattern, text, re.IGNORECASE | re.DOTALL) for pattern in INJECTION_PATTERNS)

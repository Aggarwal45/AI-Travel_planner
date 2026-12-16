# Safety layer 4: the last check, on the exact text the user will see.
# It removes personal data, links and text that looks like an attack.
# It uses rules only. Reads and writes final_text.

import re

from app.safety.patterns import INJECTION_PATTERNS
from app.safety.sanitizer import flag

REMOVED = "[removed]"

PERSONAL_DATA = {
    "an email address": r"[\w.+-]+@[\w-]+\.[\w.]+",
    # +971 50 123 4567 or 9876543210. A date or a price must not match.
    "a phone number": r"\+\d[\d\s-]{7,}\d|\b\d{10,13}\b|\b\d{5}[ -]\d{5}\b",
    # One or two letters and 6 to 8 digits. Flight numbers have at most 4 digits.
    "a passport number": r"\b[A-Z]{1,2}\d{6,8}\b",
}
# Our plans never contain links, so a link can only come from untrusted text.
LINK = r"(https?://|www\.)\S+"


def clean_output(text):
    """Return (clean text, flags)."""
    flags = []
    checks = dict(PERSONAL_DATA)
    checks["a link"] = LINK
    for name, pattern in checks.items():
        text, count = re.subn(pattern, REMOVED, text)
        if count:
            flags.append(flag("final text", f"removed {name}"))
    for pattern in INJECTION_PATTERNS:
        text, count = re.subn(pattern, REMOVED, text, flags=re.IGNORECASE)
        if count:
            flags.append(flag("final text", "removed text that looked like an instruction"))
    return text, flags


def clean_data(data):
    """Clean every text inside lists and dictionaries. The API sends data, not one text."""
    if isinstance(data, str):
        return clean_output(data)[0]
    if isinstance(data, list):
        return [clean_data(item) for item in data]
    if isinstance(data, dict):
        return {key: clean_data(value) for key, value in data.items()}
    return data


def output_guardrail(state):
    text, flags = clean_output(state["final_text"])
    return {"final_text": text, "security_flags": flags}

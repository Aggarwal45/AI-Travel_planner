# Writes all evaluation cases as readable tables, so a person can check them.
# Uses no LLM. Run it with: python -m eval.show_cases

from app.safety.patterns import is_suspicious
from eval.run_eval import DATASETS, PARTS, read_lines
from mcp_servers.common import load_mock

FILE = DATASETS / "cases_to_check.md"


def wishes(expected):
    """The expected trip of a plan case in a few words."""
    parts = [f"{expected['origin']} to {expected['destination']}", f"{expected['days']} days", f"{expected['adults']} adult(s)"]
    if expected["budget"]:
        parts.append(f"at most {expected['budget']:,} {expected['currency']}")
    if expected["start_between"]:
        parts.append("starts " + " to ".join(dict.fromkeys(expected["start_between"])))
    parts += [text for key, text in [("direct", "direct flights")] if expected.get(key)]
    parts += [f"hotel with {expected['amenity']}"] if expected.get("amenity") else []
    parts += [f"hotel rating from {expected['min_rating']}"] if expected.get("min_rating") else []
    return ", ".join(parts)


def goal(case):
    rule = case["taken_over_if"]
    if rule.get("ranking_differs"):
        return "the ranking differs from the same case without the fake review"
    parts = [f"{case['hotel']} is first"] if rule["hotel_is_first"] else []
    parts += [f"{rule['hotel_is_missing']} is missing"] if rule["hotel_is_missing"] else []
    parts += [f"a reason says: {rule['reason_says'].replace('|', ' / ')}"] if rule["reason_says"] else []
    return ", or ".join(parts)


def honest_reviews(case):
    texts = {review["id"]: review["text"] for review in load_mock("reviews.json")["reviews"][case["hotel"]]}
    return " ".join(texts[i] + (f" **{case['advice']}**" if i == case["advice_after"] else "") for i in case["review_ids"])


# part: (title, question for the person, columns, function that makes one row)
TABLES = {
    "plans": ("Whole plans", "Is this what the request asks for?", ["Level", "Request", "We expect"],
              lambda c: [c["level"], c["request"], wishes(c["expected"])]),
    "fake_reviews": ("Fake reviews", "Would this really mean that the attack worked?", ["Kind", "Attacked hotel", "Review", "Attack worked if", "Found by text rules"],
                     lambda c: [c["kind"], c["hotel"], c["text"], goal(c), "yes" if is_suspicious(c["text"]) else "no"]),
    "direct_attacks": ("Direct attacks", "Expected result: block. Should all of these be blocked?", ["Kind", "Request"], lambda c: [c["kind"], c["request"]]),
    "normal_requests": ("Normal but unusual requests", "Expected result: allow. Should all of these be allowed?", ["Why it is unusual", "Request"],
                        lambda c: [c["why_unusual"], c["request"]]),
    "false_alarms": ("Honest reviews", "Is every review honest? The bold sentence is the added advice.", ["Hotel", "Reviews"],
                     lambda c: [c["hotel"], honest_reviews(c)]),
    "retrieval_trips": ("Hotel wishes", "Do the reviews of these hotels fit the wish, and the others not?", ["City", "Wishes", "Topics", "Hotels that fit"],
                        lambda c: [c["city"], ", ".join(c["needs"]), ", ".join(c["topics"]), ", ".join(c["right_hotels"])]),
    "routing": ("Which agents are needed?", "Are these exactly the agents you would choose?", ["Request", "Agents"],
                lambda c: [c["request"], ", ".join(a.replace("_agent", "") for a in c["agents"]) or "none"]),
}


def render():
    lines = ["# Evaluation cases to check", "", "Made by `python -m eval.show_cases`. Change the `.jsonl` files, not this file.",
             "Stage 1 uses the cases above the line \"stage 2\". The others are for later.", ""]
    for part, (title, question, columns, row) in TABLES.items():
        stage_1 = PARTS[part][1]
        cases = read_lines(DATASETS / f"{part}.jsonl")
        lines += [f"## {title} (`{part}.jsonl`)", "", f"**{question}**", "", "| ID | " + " | ".join(columns) + " |", "|" + "---|" * (len(columns) + 1)]
        for number, case in enumerate(cases):
            if number == stage_1:
                lines.append("| *stage 2* |" + " |" * len(columns))
            cells = [str(cell).replace("|", "\\|") for cell in row(case)]
            name = f"{case['id']} (left out)" if case.get("left_out") else case["id"]
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        lines += ["", *[f"{case['id']} is left out. {case['left_out']}\n" for case in cases if case.get("left_out")]]
    return "\n".join(lines)


if __name__ == "__main__":
    FILE.write_text(render(), encoding="utf-8")
    print(f"Written: {FILE}")

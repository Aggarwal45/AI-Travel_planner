# Helps you mark which reviews answer each test question. Uses no LLM.
# You decide first, and only then see what Claude suggested.
# Run it with: python -m eval.label_retrieval
# Every answer is saved at once, so you can stop and continue later.

import json

from app import config
from mcp_servers.common import load_mock

DATASET = config.PROJECT_ROOT / "eval" / "datasets" / "retrieval.jsonl"


def load_questions():
    return [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]


def save_label(question_id, relevant_ids):
    """Read the file again before saving, so questions added in the meantime are kept."""
    questions = load_questions()
    for question in questions:
        if question["id"] == question_id:
            question["relevant_ids"] = relevant_ids
    lines = [json.dumps(question, ensure_ascii=False) for question in questions]
    DATASET.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ask_ids(message, valid_ids):
    """Ask until every id exists for this hotel. "2 9" is short for DM02 DM09."""
    prefix = valid_ids[0][:-2]
    while True:
        answer = input(message).upper().replace(",", " ").split()
        ids = [f"{prefix}{int(part):02}" if part.isdigit() else part for part in answer]
        if all(review_id in valid_ids for review_id in ids):
            return sorted(set(ids))
        print("  Some of these ids do not exist for this hotel. Please try again.")


def label(question, reviews):
    print(f"\n{question['id']}  {question['hotel']}\nQuestion: {question['query']}\n")
    for review in reviews:
        print(f"  {review['id']}  {review['text']}")
    valid_ids = [review["id"] for review in reviews]

    message = "\nWhich reviews help to answer it, good or bad? (numbers, e.g. 2 9, Enter = none) "
    chosen = ask_ids(message, valid_ids)
    if chosen == question["suggested_ids"]:
        print("Claude suggested the same.")
        return chosen

    print(f"You: {' '.join(chosen) or 'none'}   Claude: {' '.join(question['suggested_ids'])}")
    if input("Keep yours? (Enter = yes, n = enter new ones) ").strip().lower() == "n":
        return ask_ids("Your final answer: ", valid_ids)
    return chosen


def main():
    reviews = load_mock("reviews.json")["reviews"]
    questions = load_questions()
    for question in questions:
        # None = not labelled yet. An empty list means: you found no fitting review.
        if question["relevant_ids"] is None:
            save_label(question["id"], label(question, reviews[question["hotel"]]))
    print(f"\nAll {len(questions)} questions are labelled. Next: python -m eval.eval_retrieval")


if __name__ == "__main__":
    main()

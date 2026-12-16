# Measures how well the review search finds the right reviews, compared with a
# keyword search and with random reviews. Uses no LLM, so it is free.
# Run it with: python -m eval.eval_retrieval
# Label the questions first with: python -m eval.label_retrieval

import random
from datetime import date
from statistics import mean

from app import config
from eval.label_retrieval import load_questions
from mcp_servers import retrieval
from mcp_servers.common import load_mock

K = 5
EACH_WISH = "embeddings, one search per wish"
RANDOM_ROUNDS = 1000  # One random pick can be lucky, so we use the average of many.
RESULT_FILE = config.PROJECT_ROOT / "eval" / "results" / "retrieval.md"


def recall_at_k(found, relevant, k=K):
    """Of the reviews that are relevant, how many are in the first k?"""
    return len(set(found[:k]) & set(relevant)) / len(relevant)


def reciprocal_rank(found, relevant):
    """1 if the first result is relevant, 1/2 if the second is the first relevant one, ..."""
    for position, review_id in enumerate(found, start=1):
        if review_id in relevant:
            return 1 / position
    return 0


def error_margin(values, rounds=10000):
    """95% margin with a bootstrap: draw the questions again and again, with repeats,
    and see how much the average moves."""
    rng = random.Random(0)
    averages = sorted(mean(rng.choices(values, k=len(values))) for _ in range(rounds))
    return averages[int(0.025 * rounds)], averages[int(0.975 * rounds)]


def ids(found):
    return [review["id"] for review in found]


def measure(questions, reviews_by_hotel):
    """Return {method: (recall of every question, reciprocal rank of every question)}."""
    index = retrieval.load_index(reviews_by_hotel)
    results = {"embeddings": ([], []), EACH_WISH: ([], []), "BM25 (keywords)": ([], []), "random": ([], [])}
    for question in questions:
        reviews, relevant = reviews_by_hotel[question["hotel"]], question["relevant_ids"]
        vectors = [index[review["id"]] for review in reviews]
        # Both scores look only at the first K, because the agent sees no more than that.
        picks = {
            "embeddings": [ids(retrieval.search(question["query"], reviews, vectors, K))],
            EACH_WISH: [ids(retrieval.search_each_wish(question["query"], reviews, vectors, K))],
            "BM25 (keywords)": [ids(retrieval.search_bm25(question["query"], reviews, K))],
            "random": [ids(retrieval.search_random(reviews, K, seed)) for seed in range(RANDOM_ROUNDS)],
        }
        for method, found_lists in picks.items():
            recalls, ranks = results[method]
            recalls.append(mean(recall_at_k(found, relevant) for found in found_lists))
            ranks.append(mean(reciprocal_rank(found, relevant) for found in found_lists))
    return results


def with_original_labels(questions):
    """The same questions with the labels as they were before the corrections."""
    return [{**question, "relevant_ids": question.get("original_ids", question["relevant_ids"])} for question in questions]


def with_margin(values):
    low, high = error_margin(values)
    return f"{mean(values):.2f} ({low:.2f} to {high:.2f})"


def several_wishes(questions, results):
    """The two ways to search with embeddings differ only for questions with several wishes."""
    rows = [i for i, question in enumerate(questions) if "," in question["query"]]
    if not rows:
        return []
    together, apart = [[results[method][0][i] for i in rows] for method in ("embeddings", EACH_WISH)]
    return [
        f"## Several wishes in one question ({len(rows)} questions)",
        "",
        "| Method | Recall@5 |",
        "|---|---|",
        f"| One search for everything | {with_margin(together)} |",
        f"| One search per wish | {with_margin(apart)} |",
        f"| Difference | {with_margin([a - b for a, b in zip(apart, together)])} |",
        "",
    ]


def label_corrections(questions, results, original_results):
    """Show the results with both versions of the labels, so the change is not hidden."""
    corrected = [question for question in questions if "original_ids" in question]
    if not corrected:
        return []
    lines = [
        f"## Labels corrected after the first measurement ({len(corrected)} of {len(questions)})",
        "",
        "The labels below were corrected after the first results were known. Claude pointed them out,",
        "because they did not fit the review text or other labels. The student read them again and",
        "confirmed that they were slips. The main table uses the corrected labels.",
        "",
        "| Question | Hotel | Original label | Corrected label |",
        "|---|---|---|---|",
    ]
    for question in corrected:
        lines.append(
            f"| {question['query']} | {question['hotel']} "
            f"| {' '.join(question['original_ids'])} | {' '.join(question['relevant_ids'])} |"
        )
    lines += [
        "",
        "| Method | Recall@5 original | Recall@5 corrected | MRR original | MRR corrected |",
        "|---|---|---|---|---|",
    ]
    for method in results:
        (old_recalls, old_ranks), (recalls, ranks) = original_results[method], results[method]
        cells = [with_margin(values) for values in (old_recalls, recalls, old_ranks, ranks)]
        lines.append(f"| {method} | {' | '.join(cells)} |")

    rows = [i for i, question in enumerate(questions) if "," in question["query"]]
    for name, version in (("original", original_results), ("corrected", results)):
        gain = [version[EACH_WISH][0][i] - version["embeddings"][0][i] for i in rows]
        lines += ["", f"Gain from one search per wish, questions with several wishes, {name} labels: {with_margin(gain)}"]
    return lines + [""]


def render(questions, skipped, results, original_results):
    lines = [
        "# How well does the review search work? (Phase 5b)",
        "",
        f"Date: {date.today()}. Embedding model: `{retrieval.MODEL_NAME}`. No LLM was used.",
        "",
        f"Sample size: {len(questions)} questions with hand-made labels, 16 reviews per hotel, mock data.",
        "In brackets: 95% error margin (bootstrap over the questions).",
        "",
        "| Method | Recall@5 | MRR (first 5 results) |",
        "|---|---|---|",
    ]
    for method, (recalls, ranks) in results.items():
        lines.append(f"| {method} | {with_margin(recalls)} | {with_margin(ranks)} |")

    bm25_recalls, bm25_ranks = results["BM25 (keywords)"]
    for method in ("embeddings", EACH_WISH):
        recalls, ranks = results[method]
        # The same questions are used for both, so we compare them question by question.
        lines.append(
            f"| **{method}, minus BM25** | {with_margin([a - b for a, b in zip(recalls, bm25_recalls)])} "
            f"| {with_margin([a - b for a, b in zip(ranks, bm25_ranks)])} |"
        )
    lines += [
        "",
        "If the margin of the difference includes 0, we cannot say which one is better.",
        f"The planner uses: {EACH_WISH}.",
        "",
        *several_wishes(questions, results),
        *label_corrections(questions, results, original_results),
        "## Limits",
        "",
        "- Claude wrote the questions, and many use other words than the reviews. That is harder for BM25.",
        "- We chose one search per wish with these same questions, so its result may be a bit too good.",
        "- Only a few questions have several wishes, and all reviews are mock data.",
        "",
        f"Questions without any relevant review, left out: {skipped}",
        "",
        "## Recall@5 per question",
        "",
        "| Question | Hotel | Relevant | One search | One search per wish | BM25 |",
        "|---|---|---|---|---|---|",
    ]
    for question, one, each, bm25 in zip(questions, results["embeddings"][0], results[EACH_WISH][0], bm25_recalls):
        relevant = " ".join(question["relevant_ids"])
        lines.append(f"| {question['query']} | {question['hotel']} | {relevant} | {one:.2f} | {each:.2f} | {bm25:.2f} |")
    return "\n".join(lines) + "\n"


def main():
    questions = load_questions()
    missing = [question["id"] for question in questions if question["relevant_ids"] is None]
    if missing:
        # Without this, we would measure against Claude's suggestions instead of your labels.
        raise SystemExit(f"{len(missing)} questions have no label yet. Run: python -m eval.label_retrieval")

    labelled = [question for question in questions if question["relevant_ids"]]
    reviews = load_mock("reviews.json")["reviews"]
    results = measure(labelled, reviews)
    original_results = measure(with_original_labels(labelled), reviews)
    text = render(labelled, len(questions) - len(labelled), results, original_results)
    RESULT_FILE.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

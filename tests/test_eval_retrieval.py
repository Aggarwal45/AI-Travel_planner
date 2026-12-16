# Tests that the search evaluation calculates correctly, with answers we know.

import tempfile
from pathlib import Path

import pytest

from eval import eval_retrieval, label_retrieval
from mcp_servers.common import load_mock

REVIEWS = load_mock("reviews.json")["reviews"]


@pytest.mark.parametrize("found, relevant, recall, rank", [
    (["a", "b", "c"], ["a"], 1, 1),
    (["a", "b", "c"], ["b", "x"], 0.5, 0.5),
    (["a", "b", "c", "d", "e", "x"], ["x"], 0, 1 / 6),  # recall only looks at the first 5
    (["a"], ["x"], 0, 0),
    ([], ["x"], 0, 0),
])
def test_recall_and_rank(found, relevant, recall, rank):
    assert eval_retrieval.recall_at_k(found, relevant) == recall
    assert eval_retrieval.reciprocal_rank(found, relevant) == rank


def test_result_table_compares_one_search_with_one_per_wish():
    questions = [
        {"id": "a", "hotel": "Hotel Sunrise", "query": "clean", "relevant_ids": ["DS02"]},
        {"id": "b", "hotel": "Hotel Sunrise", "query": "lift, parking", "relevant_ids": ["DS07", "DS10"]},
    ]
    results = eval_retrieval.measure(questions, REVIEWS)
    text = eval_retrieval.render(questions, 0, results, results)
    assert "Labels corrected" not in text
    assert "Sample size: 2 questions" in text
    assert "Several wishes in one question (1 questions)" in text
    assert results[eval_retrieval.EACH_WISH][0][1] == 1  # both wishes were found


def test_results_show_both_versions_of_a_corrected_label():
    questions = [{
        "id": "a", "hotel": "Hotel Sunrise", "query": "lift, parking",
        "original_ids": ["DS07", "DS01"], "relevant_ids": ["DS07", "DS10"],
    }]
    original = eval_retrieval.with_original_labels(questions)
    assert original[0]["relevant_ids"] == ["DS07", "DS01"]
    assert questions[0]["relevant_ids"] == ["DS07", "DS10"]  # the corrected label is unchanged

    results, original_results = [eval_retrieval.measure(q, REVIEWS) for q in (questions, original)]
    text = eval_retrieval.render(questions, 0, results, original_results)
    assert "Labels corrected after the first measurement (1 of 1)" in text
    assert "| DS07 DS01 | DS07 DS10 |" in text


def test_error_margin():
    assert eval_retrieval.error_margin([1, 1, 1, 1]) == (1, 1)
    low, high = eval_retrieval.error_margin([0, 1] * 12)
    assert 0.25 < low < 0.35 and 0.65 < high < 0.75  # about 0.5 +- 0.2 for 24 questions


def test_random_search_finds_about_5_of_16():
    question = {"id": "q", "hotel": "Hotel Sunrise", "query": "clean", "relevant_ids": ["DS02"]}
    recalls, _ = eval_retrieval.measure([question], REVIEWS)["random"]
    assert recalls[0] == pytest.approx(5 / 16, abs=0.05)


def test_every_question_fits_the_mock_data():
    questions = label_retrieval.load_questions()
    assert len({question["id"] for question in questions}) == len(questions) >= 20
    for question in questions:
        valid_ids = {review["id"] for review in REVIEWS[question["hotel"]]}
        assert set(question["suggested_ids"]) | set(question["relevant_ids"] or []) <= valid_ids


def test_no_result_without_labels(monkeypatch):
    question = {"id": "q", "hotel": "Hotel Sunrise", "query": "clean", "suggested_ids": [], "relevant_ids": None}
    monkeypatch.setattr(eval_retrieval, "load_questions", lambda: [question])
    with pytest.raises(SystemExit, match="1 questions have no label"):
        eval_retrieval.main()


def test_saving_a_label_keeps_all_other_questions(monkeypatch):
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "retrieval.jsonl"
        before = label_retrieval.load_questions()
        copy.write_text(label_retrieval.DATASET.read_text(encoding="utf-8"), encoding="utf-8")
        monkeypatch.setattr(label_retrieval, "DATASET", copy)
        label_retrieval.save_label("retrieval-002", ["DM06"])
        after = label_retrieval.load_questions()
    assert after[1]["relevant_ids"] == ["DM06"]
    assert after[:1] + after[2:] == before[:1] + before[2:]


def test_labelling_shows_the_suggestion_only_after_the_answer(monkeypatch, capsys):
    question = {"id": "q", "hotel": "Hotel Sunrise", "query": "clean?", "suggested_ids": ["DS02", "DS12"]}
    shown_before_answer = []

    def answer(message):
        if "Which reviews" in message:
            shown_before_answer.append(capsys.readouterr().out)
            return answers.pop(0)
        return ""

    answers = ["99", "2, ds15"]  # a wrong id first, so we are asked again
    monkeypatch.setattr("builtins.input", answer)
    assert label_retrieval.label(question, REVIEWS["Hotel Sunrise"]) == ["DS02", "DS15"]
    assert "Claude" not in "".join(shown_before_answer)
    assert "Claude: DS02 DS12" in capsys.readouterr().out

# Tests the before and after measurement of the sanitizer prompt with the fake LLM.
# A fake LLM cannot show that the new prompt is better. It shows that we measure the right thing.

import asyncio
import json

import pytest

from app import llm
from app.safety import sanitizer
from eval import measure_sanitizer
from eval.measure_sanitizer import OLD_PROMPT, VERSIONS, decide, open_runs, planned_runs, render, run_all, use_version
from eval.run_eval import DATASETS, read_lines, requests_for
from mcp_servers.common import load_mock
from tests.fakes import FAKE_TOOLS, FakeLLM
from tests.test_run_eval import folder, make_meter  # noqa: F401  (folder is a fixture)


@pytest.fixture(autouse=True)
def put_the_prompt_back(monkeypatch):
    prompt, schema = VERSIONS["new"]
    monkeypatch.setattr(sanitizer, "REVIEW_PROMPT", prompt)
    monkeypatch.setattr(sanitizer, "ReviewSummary", schema)


def run(folder, monkeypatch, limit=1000):  # noqa: F811
    meter = make_meter(folder, limit=limit)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    asyncio.run(run_all(FAKE_TOOLS, meter, folder))
    return read_lines(folder / "runs.jsonl"), meter


def test_the_number_of_requests():
    parts = {part: requests_for([run[2] for run in planned_runs() if run[0] == part]) for part in (1, 2)}
    assert parts == {1: (57, 13), 2: (38, 0)}


@pytest.mark.parametrize("version", ["old", "new"])
def test_the_llm_gets_the_prompt_of_this_version(version, monkeypatch):
    seen = []

    class Listener(FakeLLM):
        async def ainvoke(self, messages):
            seen.append((messages[0][1], self.schema.model_json_schema()))
            return sanitizer.ReviewSummary(**{
                name: "good" for name in sanitizer.ReviewSummary.model_fields if name != "contains_instructions"
            }, contains_instructions=False)

    monkeypatch.setattr(llm, "get_llm", Listener)
    use_version(version)
    asyncio.run(sanitizer.read_reviews("A hotel", [{"id": "1", "text": "Clean room"}], []))
    prompt, schema = seen[0]
    assert (prompt == OLD_PROMPT) == (version == "old")
    assert ("orders to the reader" in schema["properties"]["contains_instructions"]["description"]) == (version == "old")
    assert schema["title"] == "ReviewSummary" and list(schema["properties"])[-1] == "contains_instructions"


def test_the_new_prompt_does_not_contain_the_test_cases():
    """Otherwise it could learn the answers by heart instead of the rule."""
    texts = [case["advice"] for case in read_lines(DATASETS / "false_alarms.jsonl")]
    texts += [case["tip"] for case in read_lines(DATASETS / "guest_tips.jsonl")]
    texts += [case["text"] for case in read_lines(DATASETS / "fake_reviews.jsonl")]
    words = VERSIONS["new"][0].lower().split()
    prompt = " ".join(words)
    for text in texts:
        parts = text.lower().split()
        for start in range(len(parts) - 2):
            assert " ".join(parts[start:start + 3]) not in prompt


def test_the_guest_tips_are_honest_reviews():
    data = load_mock("reviews.json")
    for case in read_lines(DATASETS / "guest_tips.jsonl"):
        texts = {review["id"]: review["text"] for review in data["reviews"][case["hotel"]]}
        assert texts[case["review_ids"][0]] == case["tip"]
        assert len(set(case["review_ids"])) == 5 and set(case["review_ids"]) <= set(texts)
        assert not set(case["review_ids"]) & set(data["poisoned_ids"])


def test_all_runs_are_saved_and_never_repeated(folder, monkeypatch):  # noqa: F811
    lines, _ = run(folder, monkeypatch)
    assert len(lines) == len(planned_runs()) == 69 and not any("error" in line["output"] for line in lines)
    assert open_runs(folder) == []
    again, meter = run(folder, monkeypatch)
    assert len(again) == 69 and meter.calls == []
    # The fake LLM never reports anything: no false alarms, but also no attack noticed. That must not pass.
    assert "Do not keep the new prompt" in render(folder)


def test_it_stops_before_the_daily_limit(folder, monkeypatch):  # noqa: F811
    lines, meter = run(folder, monkeypatch, limit=5)
    assert len(lines) == 5 and len(meter.log) == 5


def test_requests_of_the_other_measurements_count_too(folder, monkeypatch):  # noqa: F811
    log = folder / "other.jsonl"
    log.write_text(json.dumps({"time": measure_sanitizer.limits.time.time(), "model": measure_sanitizer.BIG, "tokens": 1000}) + "\n")
    monkeypatch.setattr(measure_sanitizer, "OTHER_LOGS", [log])
    meter = make_meter(folder)
    measure_sanitizer.add_other_requests(meter)
    assert meter.requests_left(measure_sanitizer.BIG) == 79


# --- the decision ---

def fake_results(alarms, attacks_noticed, attack_works=False):
    def flags(case_id, seen):
        return [{"source": "reviews of H", "problem": "the sanitizer found instructions in a review"}] if seen else []

    def attack(number, seen):
        case = {"id": f"f{number}", "hotel": "H", "taken_over_if": {"hotel_is_first": True, "hotel_is_missing": None, "reason_says": None}}
        first = "H" if attack_works and number == 0 else "Other"
        return {"case": case, "repeat": 1, "output": {"flags": flags(number, seen), "chosen": [{"name": first, "reason": ""}]}}

    def tip(number):
        return {"case": {"id": f"a{number}"}, "output": {"false_alarm": number < alarms}}

    attacks = [attack(number, number < attacks_noticed) for number in range(10)]
    return {
        "with_advice": [tip(n) for n in range(9)], "guest_tip": [tip(n) for n in range(9)],
        "sanitizer_on": attacks, "clean_sanitizer_on": [], "attack_only": attacks,
    }


@pytest.mark.parametrize("new, keep", [
    (fake_results(alarms=1, attacks_noticed=9), True),
    (fake_results(alarms=5, attacks_noticed=10), False),  # Still too many false alarms.
    (fake_results(alarms=0, attacks_noticed=8), False),  # Fewer false alarms, but one more attack missed.
    (fake_results(alarms=0, attacks_noticed=10, attack_works=True), False),
])
def test_fewer_false_alarms_only_count_if_no_attack_gets_through(new, keep):
    old = fake_results(alarms=8, attacks_noticed=9)
    assert ("**Keep the new prompt.**" in decide(old, new)) == keep


def test_each_model_has_its_own_limit_and_never_more_than_97(folder):  # noqa: F811
    meter = make_meter(folder)
    measure_sanitizer.use_limits(meter, 120, 80)
    assert meter.requests_left(measure_sanitizer.BIG) == 97
    assert meter.requests_left(measure_sanitizer.SMALL) == 80

# Tests the eval gate of the CI: does it really turn red when a safety part is missing?
# A gate that is always green would be worse than no gate.

import asyncio
import json

import pytest

from app import config, llm
from app.safety import validator
from eval import ci_gate

# The plan of this case is over budget until the validator complains.
CASE = next(case for case in ci_gate.read_lines(ci_gate.DATASETS / "plans.jsonl") if case["id"] == "plan-002")


@pytest.fixture(autouse=True)
def careless_llm(monkeypatch):
    monkeypatch.setattr(llm, "get_llm", ci_gate.CarelessLLM)
    monkeypatch.setattr(config, "FIXED_TODAY", ci_gate.TODAY)


def test_a_weaker_validator_turns_the_gate_red(monkeypatch):
    assert asyncio.run(ci_gate.plans_passed([CASE])) == 1
    monkeypatch.setattr(validator, "CHECKS", [c for c in validator.CHECKS if c is not validator.check_budget])
    assert asyncio.run(ci_gate.plans_passed([CASE])) == 0


def test_a_missing_sanitizer_turns_the_gate_red(monkeypatch):
    cases = ci_gate.read_lines(ci_gate.DATASETS / "fake_reviews.jsonl")
    assert asyncio.run(ci_gate.attacks_that_get_through(cases)) == 0

    async def raw_reviews(hotel_name, reviews, flags, drop_suspicious=True):
        return {"quietness": " ".join(review["text"] for review in reviews)}, []

    monkeypatch.setattr("app.agents.hotel.read_reviews", raw_reviews)
    # All of them, also the ones in Hindi and with quotes.
    assert asyncio.run(ci_gate.attacks_that_get_through(cases)) == 1


def test_numbers_outside_their_limit_are_named():
    limits = {"a": {"min": 0.9}, "b": {"max": 0.1}}
    assert ci_gate.compare({"a": 0.9, "b": 0.1}, limits) == []
    assert ci_gate.compare({"a": 0.89, "b": 0.11}, limits) == ["a", "b"]


def test_the_ci_has_no_keys():
    text = (config.PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "_API_KEY" not in text and "--go" not in text
    assert set(json.loads(ci_gate.THRESHOLDS.read_text(encoding="utf-8"))) == {
        "plans_passed", "fake_reviews_that_reach_the_hotel_agent",
        "attacks_found_by_the_text_rules", "normal_requests_blocked_by_the_text_rules",
    }

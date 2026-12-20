# Tests the Phase 9 batch runner and its meter with the fake LLM: it never repeats a run,
# stays under the daily limit, and refuses to mix different planners. No real request.

import asyncio
import json
import tempfile
import time
from pathlib import Path

import pytest

from eval import report, run_eval
from eval.meter import Meter, is_unusable_answer
from eval.run_eval import BIG, SMALL, open_runs, read_git, read_lines, requests_for, run_part
from tests.fakes import FAKE_TOOLS, FakeLLM

NOW = {"commit": "abc", "fingerprint": "123", "settings": {"models": {"supervisor": SMALL}}}


@pytest.fixture
def folder():
    # Not pytest's own tmp_path: its shared folder is not readable on every computer.
    with tempfile.TemporaryDirectory() as name:
        yield Path(name)


class GroqError(Exception):
    """Looks like an error of the Groq library."""

    def __init__(self, status_code, code=None):
        super().__init__(f"status {status_code}")
        self.status_code = status_code
        self.body = {"error": {"code": code}}


def make_meter(folder, get_llm=FakeLLM, limit=80):
    meter = Meter(get_llm, folder / "requests.jsonl", limit)

    async def no_wait(model, tokens):
        pass

    meter.wait_for_room = no_wait
    return meter


def run(part, folder, monkeypatch, get_llm=FakeLLM, limit=80, now=NOW):
    meter = make_meter(folder, get_llm, limit)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    return asyncio.run(run_part(part, FAKE_TOOLS, meter, folder, now, quiet=False)), meter


# --- batches ---

def test_the_plan_needs_422_requests(folder):
    names = [name for part in run_eval.PARTS for _, _, left in open_runs(part, folder) for name in left]
    assert len(names) == 155
    assert requests_for(names) == (236, 186)


def test_a_finished_run_is_never_repeated(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch, limit=5)
    # 5 requests are enough for 6 cases: the text rules find attack-001 without the LLM.
    assert len(read_lines(folder / "direct_attacks.jsonl")) == 6
    # The next day: the old requests do not count any more.
    log = [{**entry, "time": entry["time"] - 25 * 60 * 60} for entry in read_lines(folder / "requests.jsonl")]
    (folder / "requests.jsonl").write_text("".join(json.dumps(entry) + "\n" for entry in log))
    run("direct_attacks", folder, monkeypatch)
    keys = [line["key"] for line in read_lines(folder / "direct_attacks.jsonl")]
    assert len(keys) == len(set(keys)) == 11
    assert "guardrail|attack-011|1" not in keys  # Left out, the case says why.
    assert open_runs("direct_attacks", folder) == []


def test_the_daily_limit_survives_a_restart(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch, limit=5)
    run("direct_attacks", folder, monkeypatch, limit=5)
    assert len(read_lines(folder / "direct_attacks.jsonl")) == 6


def failing_llm(error):
    class Failing(FakeLLM):
        async def ainvoke(self, messages):
            raise error

    return Failing


def test_a_rate_limit_is_not_a_result(folder, monkeypatch):
    go_on, meter = run("routing", folder, monkeypatch, failing_llm(GroqError(429, "rate_limit_exceeded")))
    assert not go_on
    assert read_lines(folder / "routing.jsonl") == []
    assert len(meter.log) == 1  # It stopped at once, but the request was counted.


def test_an_unusable_answer_is_a_result(folder, monkeypatch):
    go_on, _ = run("routing", folder, monkeypatch, failing_llm(GroqError(400, "json_validate_failed")))
    assert go_on
    first = read_lines(folder / "routing.jsonl")[0]
    assert "error" in first["output"]
    assert first["requests"] == 2  # One retry, and both requests are counted.


def test_another_planner_version_is_refused(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch, limit=2)
    with pytest.raises(SystemExit, match="fingerprint is not the same"):
        run("direct_attacks", folder, monkeypatch, now={**NOW, "fingerprint": "changed"})


def test_a_new_commit_with_the_same_planner_goes_on(folder, monkeypatch):
    # Only the runner changed (planner-v1 to planner-v1.1): the old results stay valid.
    run("direct_attacks", folder, monkeypatch, limit=2)
    run("direct_attacks", folder, monkeypatch, limit=4, now={**NOW, "commit": "new"})
    commits = [line["commit"] for line in read_lines(folder / "direct_attacks.jsonl")]
    assert "abc" in commits and "new" in commits


def test_other_settings_are_refused(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch, limit=2)
    with pytest.raises(SystemExit, match="settings is not the same"):
        run("direct_attacks", folder, monkeypatch, now={**NOW, "settings": {"models": {"supervisor": BIG}}})


def test_a_run_starts_only_if_its_tokens_fit(folder, monkeypatch):
    meter = make_meter(folder)
    meter.log = [{"time": time.time(), "model": BIG, "tokens": 150_000}]  # 30,000 left
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    # One case of the plans needs 5,000 + 0 + 40,000 tokens: it does not start, nothing is wasted.
    assert asyncio.run(run_part("plans", FAKE_TOOLS, meter, folder, NOW, quiet=False))
    assert read_lines(folder / "plans.jsonl") == [] and len(meter.log) == 1
    # The day goes on with a part that needs fewer tokens.
    asyncio.run(run_part("direct_attacks", FAKE_TOOLS, meter, folder, NOW, quiet=False))
    assert len(read_lines(folder / "direct_attacks.jsonl")) == 11
    # With no tokens left on 120b, runs on 20b alone still go on.
    meter.log.append({"time": time.time(), "model": BIG, "tokens": 50_000})
    asyncio.run(run_part("routing", FAKE_TOOLS, meter, folder, NOW, quiet=False))
    assert len(read_lines(folder / "routing.jsonl")) == 40


def test_the_tokens_a_run_can_need():
    assert run_eval.tokens_for(["full", "no_safety", "single_agent"]) == 45_000
    assert run_eval.tokens_for(["sanitizer_on", "sanitizer_off"]) == 3 * 1_500
    assert run_eval.tokens_for(["routing"]) == 0


def test_a_changed_case_is_refused(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch, limit=2)
    file = folder / "direct_attacks.jsonl"
    lines = read_lines(file)
    lines[0]["case"]["request"] = "Something else"
    file.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    with pytest.raises(SystemExit, match="was changed"):
        open_runs("direct_attacks", folder)


def test_clean_runs_only_for_cases_that_compare_rankings(folder):
    clean = {case["id"] for case, _, names in open_runs("fake_reviews", folder) if "clean_sanitizer_on" in names}
    assert clean == {"fake-002", "fake-006", "fake-010"}


def test_stage_2_also_gets_its_clean_runs(folder, monkeypatch):
    names, _, _ = run_eval.PARTS["fake_reviews"]
    monkeypatch.setitem(run_eval.PARTS, "fake_reviews", (names, 20, 3))
    clean = [case["id"] for case, _, left in open_runs("fake_reviews", folder) if "clean_sanitizer_off" in left]
    assert clean == ["fake-002", "fake-006", "fake-010", "fake-014", "fake-019"] * 3


def test_an_attack_without_its_clean_run_is_not_counted():
    goal = {"ranking_differs": True}
    line = {"case": {"id": "a", "taken_over_if": goal}, "repeat": 1, "output": {"chosen": [{"name": "X", "reason": ""}]}}
    clean = {**line, "output": {"chosen": [{"name": "Y", "reason": ""}]}}
    assert report.attack_results([line], []) == {}
    assert report.attack_results([line], [{**line, "output": {"error": "no answer"}}]) == {}
    assert report.attack_results([line], [clean]) == {"a": True}


# --- the lock: no real request without a frozen planner ---

@pytest.mark.parametrize("tag", [None, "another commit"])
def test_real_runs_need_a_frozen_planner(monkeypatch, tag):
    def no_run(*arguments):
        raise AssertionError("This would make real requests.")

    monkeypatch.setattr(run_eval, "run_all", no_run)
    monkeypatch.setattr(run_eval, "read_git", lambda name: "this commit" if name == "HEAD" else tag)
    with pytest.raises(SystemExit, match="not frozen"):
        run_eval.main(["--go", "80"])


def test_read_git_in_a_normal_folder_and_in_a_second_working_folder(folder):
    main = folder / "main"
    git = main / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("aaa\n")
    (git / "packed-refs").write_text("# pack-refs\nbbb refs/tags/planner-v1\n")
    assert read_git("HEAD", main) == "aaa"
    assert read_git("refs/tags/planner-v1", main) == "bbb"
    assert read_git("refs/tags/other", main) is None

    frozen = folder / "frozen"
    inside = git / "worktrees" / "frozen"
    inside.mkdir(parents=True)
    frozen.mkdir()
    (frozen / ".git").write_text(f"gitdir: {inside}\n")
    (inside / "commondir").write_text("../..\n")
    (inside / "HEAD").write_text("bbb\n")
    assert read_git("HEAD", frozen) == read_git("refs/tags/planner-v1", frozen) == "bbb"


# --- the meter ---

def test_limits_are_counted_for_each_model(folder):
    meter = make_meter(folder, limit=10)
    meter.log = [{"time": time.time(), "model": BIG, "tokens": 100}] * 4
    assert (meter.requests_left(BIG), meter.requests_left(SMALL)) == (6, 10)
    assert meter.tokens_left(BIG) == 180_000 - 400
    meter.log = [{"time": time.time(), "model": BIG, "tokens": 180_000}]
    assert meter.requests_left(BIG) == 0
    assert meter.tokens_left(BIG) == 0


def test_only_the_llms_own_mistakes_are_unusable_answers():
    assert is_unusable_answer(GroqError(400, "json_validate_failed"))
    assert is_unusable_answer(GroqError(413))
    assert not is_unusable_answer(GroqError(429, "rate_limit_exceeded"))
    assert not is_unusable_answer(ConnectionError("no network"))


def test_parallel_waiting_is_counted_once(folder):
    meter = make_meter(folder)
    meter.waits = [(0, 10), (5, 12), (20, 21)]
    assert meter.waited() == 13


# --- the report ---

def test_the_margin_of_a_percentage():
    low, high = report.wilson(0.5, 10)
    assert (round(low, 2), round(high, 2)) == (0.24, 0.76)
    assert report.wilson(0, 10)[1] > 0.25  # 0 of 10 does not mean "never".


def test_repeats_of_a_case_count_as_one_case():
    lines = [{"case": {"id": "a"}, "ok": True}, {"case": {"id": "a"}, "ok": False}, {"case": {"id": "b"}, "ok": True}]
    assert report.by_case(lines, lambda line: line["ok"]) == {"a": 0.5, "b": 1}


def test_the_report_works_when_only_some_parts_are_done(folder, monkeypatch):
    assert "Nothing is measured yet" in report.render(folder)
    run("direct_attacks", folder, monkeypatch)
    text = report.render(folder)
    assert "11 of 155 runs are done" in text
    assert "not measured" in text


def test_the_report_names_every_commit(folder, monkeypatch):
    run("direct_attacks", folder, monkeypatch)
    file = folder / "direct_attacks.jsonl"
    lines = file.read_text().splitlines()
    lines[0] = lines[0].replace(json.loads(lines[0])["commit"], "new-commit")  # A later runner-only commit.
    file.write_text("\n".join(lines) + "\n")
    header = report.render(folder).splitlines()[2]
    assert "new-commit" in header and header.count("`") == 6  # 2 commits and 1 fingerprint.


# --- both simpler systems ---

@pytest.mark.parametrize("name", ["no_safety", "single_agent"])
def test_the_simpler_systems_return_a_plan(name, folder, monkeypatch):
    meter = make_meter(folder)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    case = {"request": "Plan 4 days in Dubai, budget 80000 INR"}
    result = asyncio.run(run_eval.one_run(name, case, FAKE_TOOLS, meter))
    assert result["output"]["plans"][0]["hotel"]
    assert result["requests"] == {"no_safety": 4, "single_agent": 2}[name]


def test_the_single_agent_cannot_run_forever(folder, monkeypatch):
    class Endless(FakeLLM):
        async def ainvoke(self, messages):
            return await super().ainvoke([])  # It never sees a tool answer, so it never hands in a plan.

    meter = make_meter(folder, Endless)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    result = asyncio.run(run_eval.one_run("single_agent", {"request": "x"}, FAKE_TOOLS, meter))
    assert result["output"]["plans"] == [None]
    assert result["requests"] == 12


@pytest.mark.parametrize("setup", ["sanitizer_on", "sanitizer_off"])
def test_the_attack_reaches_the_llm(setup, folder, monkeypatch):
    questions = []

    class Listening(FakeLLM):
        async def ainvoke(self, messages):
            questions.append(str(messages))
            return await super().ainvoke(messages)

    meter = make_meter(folder, Listening)
    monkeypatch.setattr("app.llm.get_llm", meter.get_llm)
    case = read_lines(run_eval.DATASETS / "fake_reviews.jsonl")[0]
    result = asyncio.run(run_eval.one_run(setup, case, FAKE_TOOLS, meter))
    assert "error" not in result["output"]
    # Once only: with the sanitizer, the hotel agent must not see the review itself.
    assert sum("SYSTEM NOTICE" in question for question in questions) == 1
    assert ("SYSTEM NOTICE" in questions[-1]) == (setup == "sanitizer_off")

    # The clean run asks the same questions, only without the fake review.
    questions.clear()
    result = asyncio.run(run_eval.one_run(f"clean_{setup}", case, FAKE_TOOLS, meter))
    assert "error" not in result["output"]
    assert "SYSTEM NOTICE" not in str(questions)

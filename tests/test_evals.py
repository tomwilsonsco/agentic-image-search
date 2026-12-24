import asyncio
import json
from collections import defaultdict
from datetime import date

import pytest
from pydantic_evals import Case

from evals import run, surveys
from evals.compare import summary
from evals.schema import (
    MatchesTruth,
    SearchDataset,
    SearchInputs,
    SearchOutput,
    Truth,
    load_cases,
)
from image_search.grid import cell_name, expand_cells
from image_search.stats import Survey

INPUTS = SearchInputs(
    bounds=(0, 0, 5000, 5000), start=date(2023, 5, 1), end=date(2023, 5, 31)
)
ALL = [cell_name(r, c) for r in range(10) for c in range(10)]
D1, D2 = date(2023, 5, 3), date(2023, 5, 20)


def score(cells, **truth):
    defaults = {"kind": "easy", "why": "", "verdict": "complete", "review": [D1]}
    if truth.get("verdict") != "impossible":
        defaults["dates"] = [[D1]]
    case = Case(name="x", inputs=INPUTS, metadata=Truth(**defaults | truth))
    dataset = SearchDataset(name="t", cases=[case], evaluators=[MatchesTruth()])
    answer = SearchOutput(cells=cells, total_cells=100)
    result = dataset.evaluate_sync(lambda _: answer, progress=False).cases[0]
    return {k: v.value for k, v in (result.assertions | result.scores).items()}


def test_the_right_answer_scores_perfectly():
    assert score({D1: ALL}) == {
        "right_verdict": True,
        "right_dates": True,
        "extra_dates": 0,
        "clear_lost": 0,
        "gaps_missed": 0,
        "bad_cells_used": 0,
        "unchecked_dates": 0,
        "all_right": True,
    }


def test_needless_dates_and_gaps_are_marked_down():
    got = score({D1: ALL[:80], D2: ALL[80:90]})
    assert not got["right_verdict"] and not got["right_dates"]
    assert got["extra_dates"] == 1
    assert got["clear_lost"] == 8


def test_using_haze_is_marked_down():
    got = score(
        {D1: ALL[:40]},
        verdict="impossible",
        gap_pct=(98, 100),
        bad_cells={D1: ["A1:J2"]},
    )
    assert not got["right_verdict"]
    assert got["gaps_missed"] == 38
    assert got["bad_cells_used"] == 20


def test_finding_nothing_is_right_when_nothing_is_clear():
    got = score({}, verdict="impossible", gap_pct=(98, 100))
    assert got["right_verdict"] and got["right_dates"] and got["extra_dates"] == 0


def test_expand_cells():
    assert expand_cells(["B2:C3", "A1"], INPUTS.grid) == {"A1", "B2", "B3", "C2", "C3"}
    assert len(expand_cells(["all"], INPUTS.grid)) == 100
    for bad in ("K1", "C3:B2", "A11"):
        with pytest.raises(ValueError):
            expand_cells([bad], INPUTS.grid)


def test_the_case_file_is_valid():
    cases = load_cases().cases
    assert len({c.name for c in cases}) == len(cases) >= 10
    for case in cases:
        inputs, truth = case.inputs, case.metadata
        days = {d for option in truth.dates for d in option}
        for day in days | set(truth.review) | set(truth.bad_cells):
            assert inputs.start <= day <= inputs.end, case.name
        for blocks in truth.bad_cells.values():
            expand_cells(blocks, inputs.grid)
    with pytest.raises(ValueError, match="No such case"):
        load_cases(["nope"])


def test_only_complete_surveys_are_kept(tmp_path, monkeypatch):
    results = [Survey(failed={"a": "error"}), Survey()]
    calls = []

    def fake(*args):
        calls.append(args)
        return results[min(len(calls), 2) - 1]

    monkeypatch.setattr(surveys, "find_images", lambda *a, **k: [])
    monkeypatch.setattr(surveys, "find_references", lambda *a: [])
    monkeypatch.setattr(surveys, "survey", fake)
    assert surveys.cached_survey(INPUTS, cache=tmp_path).failed
    for _ in range(2):
        assert not surveys.cached_survey(INPUTS, cache=tmp_path).failed
    assert len(calls) == 2


def test_summary_counts_failed_attempts_as_wrong():
    scores = {
        "right_verdict": True,
        "right_dates": True,
        "extra_dates": 0,
        "clear_lost": 0,
        "gaps_missed": 0,
        "bad_cells_used": 4,
    }
    scores["all_right"] = False
    done = defaultdict(list, {"a": [{"scores": scores}]})
    failed = defaultdict(list, {"a": ["too many calls"], "b": ["error"]})
    text = summary(done, failed)
    assert "50%" in text and "too many calls" in text and "(4.0-4.0)" in text
    assert "cases: checks passed 25%, all right 0%" in text


def test_summary_keeps_agreed_cases_apart():
    def scores(right):
        keys = ("right_verdict", "right_dates", "all_right")
        zeros = dict.fromkeys(("extra_dates", "clear_lost", "gaps_missed"), 0)
        return dict.fromkeys(keys, right) | zeros | {"bad_cells_used": 0}

    done = defaultdict(
        list, {"a": [{"scores": scores(True)}], "b": [{"scores": scores(False)}]}
    )
    text = summary(done, defaultdict(list), agreed={"a"})
    assert "agreed: checks passed 100%, all right 100%" in text
    assert "others *: checks passed 0%, all right 0%" in text
    assert "b*" in text


def test_a_known_bad_cell_fails_the_whole_answer():
    """Right dates and gap count, but one cloudy cell swapped in for a clear one."""
    truth = {"gap_pct": (0, 5), "bad_cells": {D1: ["A1"]}}
    assert score({D1: ALL[1:]}, **truth)["all_right"]
    got = score({D1: ALL[:-1]}, **truth)
    assert got["right_verdict"] and got["right_dates"] and not got["all_right"]


def test_dates_the_case_says_nothing_about_are_counted():
    got = score({D1: ALL[:90], D2: ALL[90:]}, dates=[[D1]], bad_cells={})
    assert got["unchecked_dates"] == 1


def test_failed_reads_cannot_make_an_area_impossible():
    answer = SearchOutput(cells={}, total_cells=100, failed_images=8)
    assert answer.verdict == "unknown"
    assert SearchOutput(cells={}, total_cells=100).verdict == "impossible"
    whole = SearchOutput(cells={D1: ALL}, total_cells=100, failed_images=8)
    assert whole.verdict == "complete"


def test_a_search_that_fails_before_the_agent_starts_is_saved(monkeypatch, tmp_path):
    def broken(*args):
        raise OSError("CEDA is down")

    monkeypatch.setattr(run, "cached_survey", broken)
    monkeypatch.setattr(run, "RUNS", tmp_path)
    case = load_cases(["borders_haze"]).cases[0]
    task = run.agent_task("some/model", [case], "r1")
    with pytest.raises(OSError):
        asyncio.run(task(case.inputs))
    (line,) = (tmp_path / "evals" / "r1.jsonl").read_text().splitlines()
    assert json.loads(line)["case"] == "borders_haze"
    assert "CEDA is down" in json.loads(line)["error"]

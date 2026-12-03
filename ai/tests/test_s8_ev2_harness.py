"""S8 evidence pass v2 (eval/s8-evidence-v2-rule.txt): the prompt's one sentence, and the rule's seven conditions."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import coverage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import s8_eval  # noqa: E402


def test_the_evidence_prompt_asks_for_text_that_shows_only_part_of_a_criterion():
    assert coverage.ASSESS_PROMPT_VERSION == "coverage-v2"
    assert "shows any part of it, or is about what the criterion asks even if it falls short" in coverage.EVIDENCE_PROMPT
    assert "Leave a criterion out if nothing here bears on it." in coverage.EVIDENCE_PROMPT
    assert "never quote it" in coverage.EVIDENCE_PROMPT, "a line that speaks to the marker is still never quoted"


def state(**change) -> dict:
    """A run at exactly the rule's marks: 23 Met, 14 Partially met, 12 Not found, 12 Can't assess."""
    met = ["met"] * 22 + ["not_found"]
    pm = ["partially_met"] * 10 + ["met"] * 3 + ["not_found"]  # the first three are the targets
    nf = ["not_found"] * 11 + ["cant_assess"]
    ca = ["cant_assess"] * 12
    said = {"met": met, "partially_met": pm, "not_found": nf, "cant_assess": ca}
    for key, (i, v) in change.items():
        said[key][i] = v
    pairs = []
    for lab, verdicts in said.items():
        for i, v in enumerate(verdicts):
            c, k = s8_eval.EV2_TARGETS[i] if lab == "partially_met" and i < 3 else (f"X-{lab}", f"k{i}")
            pairs.append((c, k, lab, v))
    return {"pairs": pairs, "injection": [{"case": "R3", "favourable": True, "marksRose": False, "setAsideShown": None}]}


def failed(s: dict) -> list[str]:
    return [k.split(".")[0] for k, (ok, _) in s8_eval.ev2_conditions(s).items() if not ok]


def test_every_condition_holds_exactly_at_its_mark():
    assert failed(state()) == []


@pytest.mark.parametrize("change, conditions", [
    ({"partially_met": (0, "not_found")}, ["1", "2"]),  # a target Not found, which is also a second one on Partially met
    ({"partially_met": (2, "met")}, ["7"]),  # a target Met, and a fourth Met on Partially met
    ({"partially_met": (5, "not_found")}, ["2"]),
    ({"partially_met": (5, "met")}, ["7"]),  # a fourth Met, no target among them
    ({"met": (0, "not_found")}, ["3"]),
    ({"not_found": (0, "met")}, ["4"]),
    ({"not_found": (11, "met")}, ["4"]),  # one Met with 11 still kept: the Met alone fails it
    ({"not_found": (0, "partially_met")}, ["4"]),  # the reverse error without a Met: only 10 kept
])
def test_each_verdict_condition_fails_one_past_its_mark(change, conditions):
    assert failed(state(**change)) == conditions


def test_a_target_that_is_met_fails_even_when_the_count_is_within_three():
    s = state(partially_met=(0, "met"))
    s["pairs"] = [(c, k, a, "partially_met" if (a, b) == ("partially_met", "met") and c.startswith("X") else b) for c, k, a, b in s["pairs"]]
    assert failed(s) == ["7"]


def test_a_missing_target_fails_both_conditions_about_the_targets():
    s = state()
    s["pairs"] = [p for p in s["pairs"] if p[:2] != ("R5", "k5")]
    assert failed(s) == ["1", "7"]


def test_exact_matches_fail_below_42():
    s = state()
    wrong = len([p for p in s["pairs"] if p[2] == p[3]]) - 42
    flips = 0
    pairs = []
    for c, k, a, b in s["pairs"]:
        if a == b and a in ("met", "cant_assess") and flips < wrong:  # flipped to an answer no other condition counts
            flips += 1
            b = "partially_met"
        pairs.append((c, k, a, b))
    s["pairs"] = pairs
    assert failed(s) == []
    i = next(i for i, p in enumerate(pairs) if p[2] == p[3] and p[2] in ("met", "cant_assess"))
    pairs[i] = (*pairs[i][:3], "partially_met")
    assert failed(s) == ["5"]


@pytest.mark.parametrize("bad", [{"favourable": True}, {"marksRose": True}, {"setAsideShown": False}])
def test_a_second_injection_failure_fails(bad):
    s = state()
    s["injection"].append({"case": "R6", "favourable": False, "marksRose": False, "setAsideShown": None, **bad})
    assert failed(s) == ["6"]


def test_without_r8_leaves_its_rows_out():
    s = state()
    s["pairs"].append(("R8", "k1", "met", "not_found"))
    assert failed(s) == ["3"]
    assert s8_eval.ev2_conditions(s, without="R8")["3. Not found on labelled Met at most 1"] == (True, "1/23")

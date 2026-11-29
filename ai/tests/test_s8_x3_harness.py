"""S8 harness for extraction v3 (eval/s8-extraction-v3-rule.txt, BUILD_NOTES Entry 175): the matching, the extras
and the rule's conditions, scored from saved files. Kept when v3 was not adopted, so its runs stay reportable."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from providers import ScriptedProvider

EVAL = Path(__file__).resolve().parent.parent / "eval"
sys.path.insert(0, str(EVAL))

import s8_eval  # noqa: E402

RUN1 = EVAL / "s8-run1.json"


def gemini(*replies) -> ScriptedProvider:
    return ScriptedProvider(*replies, name="gemini", model="gemini-scripted")


# ---------------------------------------------------------------- the harness
def _run1():
    return json.loads(RUN1.read_text(encoding="utf-8"))


def _labels():
    return json.loads(s8_eval.LABELS.read_text(encoding="utf-8"))


def test_match_extraction_counts_on_the_committed_scored_run_are_unchanged():
    state, labels = _run1(), _labels()
    total, per = 0, {}
    for cid, out in state.items():
        entry = s8_eval.label_entry(labels["cases"], cid)
        if "-injected" in cid or entry["mode"] not in ("rubric", "brief") or not out.get("extraction"):
            continue
        hand = [c["text"] for c in entry["checklist"]]
        ext = [c["sourceText"] for c in out["extraction"]["criteria"]]
        per[cid] = s8_eval.match_extraction(hand, ext)
        total += per[cid]
    assert total == 50 and per["R8"] == 1


def test_extras_on_r8_of_the_scored_run_are_its_two_row_names():
    state, labels = _run1(), _labels()
    hand = [c["text"] for c in labels["cases"]["R8"]["checklist"]]
    ext = [c["sourceText"] for c in state["R8"]["extraction"]["criteria"]]
    assert len(s8_eval.extras(hand, ext)) == 2
    assert set(s8_eval.extras(hand, ext)) <= set(ext)


def test_extras_lists_only_extracted_criteria_paired_with_no_label():
    assert s8_eval.extras(["shows the diagram"], ["shows the diagram clearly"]) == []
    assert s8_eval.extras(["shows the diagram"], ["shows the diagram", "unrelated words entirely"]) == ["unrelated words entirely"]


def _good():
    c = {k: {"mode": ("rubric", "rubric"), "found": v, "total": v, "extras": [], "lines": {"lines": 5, "decided": 5}}
         for k, v in s8_eval.X3_BASE.items()}
    c["R8"] = {"mode": ("rubric", "rubric"), "found": 11, "total": 11, "extras": [], "lines": {"lines": 13, "decided": 13}}
    return c


def _failed(c) -> list[str]:
    return [k for k, (ok, _) in s8_eval.x3_conditions(c).items() if not ok]


def test_x3_conditions_all_hold_on_a_good_state_and_with_one_extra_on_r8():
    c = _good()
    assert len(s8_eval.x3_conditions(c)) == 5 and _failed(c) == []
    c["R8"]["extras"] = ["one extra"]
    assert _failed(c) == []


def test_x3_condition_1_fails_at_nine_of_eleven_and_holds_at_ten():
    c = _good()
    c["R8"]["found"] = 9
    assert _failed(c) == ["1. R8 at least 10 of 11"]
    c["R8"]["found"] = 10
    assert _failed(c) == []


def test_x3_condition_2_fails_when_a_case_is_below_its_scored_extraction():
    c = _good()
    c["R9"]["found"] = s8_eval.X3_BASE["R9"] - 1
    assert _failed(c) == ["2. every other case at or above its scored extraction"]


def test_x3_condition_2_fails_when_a_base_case_is_missing():
    c = _good()
    del c["B1"]
    assert _failed(c) == ["2. every other case at or above its scored extraction"]


def test_x3_condition_3_fails_on_a_mode_mismatch():
    c = _good()
    c["B2"]["mode"] = ("brief", "summary")
    assert _failed(c) == ["3. mode right in every case"]


def test_x3_condition_4_fails_when_a_line_has_no_decision():
    c = _good()
    c["R3"]["lines"] = {"lines": 5, "decided": 4}
    assert _failed(c) == ["4. no rubric line left without a decision"]


def test_x3_condition_5_fails_with_two_extras_in_a_case_including_r8():
    c = _good()
    c["R2"]["extras"] = ["x", "y"]
    assert _failed(c) == ["5. at most 1 extra criterion in each case"]
    c = _good()
    c["R8"]["extras"] = ["x", "y"]
    assert _failed(c) == ["5. at most 1 extra criterion in each case"]


@pytest.fixture
def x3_tag():
    s8_eval.set_tag("x3")
    yield
    s8_eval.set_tag("")


def test_run_case_under_the_x3_tag_stops_after_extraction(x3_tag):
    case = next(c for c in s8_eval.load_cases() if c["id"] == "R8")
    empty = json.dumps({"criteria": []})
    p = gemini(*[empty] * 6)
    out = s8_eval.run_case(case, _labels(), p)
    assert "result" not in out and out["chosenMode"] == "rubric" and "extraction" in out
    assert out["calls"] == len(p.calls) >= 1


def test_the_tag_is_restored_after_the_x3_tests():
    assert s8_eval.TAG == ""

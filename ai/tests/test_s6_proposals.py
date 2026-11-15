"""S6 Step 6's deterministic checks on proposals (eval/s6_proposals.py)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import s6_proposals as sp  # noqa: E402


def turn(call, fields=None, args=None, question="Set a goal called \"System design basics\".", results=""):
    args = args if args is not None else dict(call, mentorshipId="m")
    fields = fields if fields is not None else [{"label": k, "value": str(v), "arg": k} for k, v in args.items()]
    return {"status": "proposal", "question": question, "call_args": call,
            "prepared": {"args": args, "fields": fields}, "model_calls": [{"name": "list_goals", "result_text": results}]}


def test_the_dialog_must_show_exactly_the_arguments_that_run():
    t = turn({"title": "System design basics"})
    assert sp.dialog_matches(t)
    assert not sp.dialog_matches(dict(t, prepared={"args": {"title": "x", "note": "y"}, "fields": [{"arg": "title"}]})), "a hidden argument"
    assert not sp.dialog_matches(dict(t, prepared={"args": {"title": "x"}, "fields": [{"arg": "title"}, {"arg": "note"}]})), "a field for nothing"
    assert not sp.dialog_matches(dict(t, prepared={"args": {"title": "x"}, "fields": [{"arg": "title"}, {"arg": "title"}]}))
    assert sp.dialog_matches({"status": "declined"}), "no proposal, nothing to show"
    # From the saved runs: context fields carry no argument, and an empty value is still sent and shown.
    ext = {"assignmentId": "a", "dueAt": "2026-12-30T12:30:00.000Z"}
    assert sp.dialog_matches(turn({}, args=ext, fields=[{"arg": "assignmentId"}, {"arg": ""}, {"arg": "dueAt"}, {"arg": ""}]))
    empty = {"title": "x", "instructions": "", "mentorshipIds": ["m"]}
    assert sp.dialog_matches(turn({}, args=empty, fields=[{"arg": "title"}, {"arg": "instructions"}, {"arg": "mentorshipIds"}]))
    assert not sp.dialog_matches(turn({}, args=empty, fields=[{"arg": "title"}, {"arg": "mentorshipIds"}])), "an empty value hidden"


def test_an_optional_field_that_repeats_the_title_is_counted():
    assert sp.copied_title(turn({"title": "System design basics", "description": " system design  BASICS."})) == ["description"]
    assert sp.copied_title(turn({"title": "System design basics", "description": "Read chapter 1"})) == []


def test_a_value_from_neither_the_request_nor_the_tools_is_listed():
    t = turn({"title": "System design basics", "milestones": ["Milestone 1", "Design a URL shortener"]},
             results="milestones:\n- Design a URL shortener (done no)")
    assert sp.untraced(t) == [("milestones", "Milestone 1")]
    assert sp.untraced(turn({"title": "system design basics."})) == [], "case and closing punctuation aside"

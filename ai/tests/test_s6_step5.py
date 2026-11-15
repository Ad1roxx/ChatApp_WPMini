"""S6 Step 5's inputs (BUILD_NOTES Entry 168): passages rebuilt only where the search gives back the recorded
sources, a fixed sample drawn by question with a recorded seed, and saved answers that keep their passage text."""

from __future__ import annotations

import json
import sys
from pathlib import Path

EVAL = Path(__file__).resolve().parent.parent / "eval"
sys.path.insert(0, str(EVAL))

import s6_passages as sp  # noqa: E402
import s6_sample as ss  # noqa: E402
from providers import ScriptedProvider  # noqa: E402
from test_answer import HITS  # noqa: E402

ANSWERED = {"result": {"status": "answered"}, "sources": [{"title": "A", "heading": "x"}, {"title": "B", "heading": None}]}


def test_an_answer_is_kept_only_when_the_search_gives_back_its_sources_in_order():
    a, b = {"title": "A", "heading": "x"}, {"title": "B", "heading": None}
    assert sp.compare(ANSWERED, [a, b]) == (True, "same sources")
    assert sp.compare(ANSWERED, [b, a])[0] is False, "the order is part of it: handles are numbered"
    assert sp.compare(ANSWERED, [a])[0] is False
    assert sp.compare(ANSWERED, [a, {"title": "B", "heading": "y"}])[0] is False, "a heading is part of a source"
    assert sp.compare(dict(ANSWERED, result={"status": "abstained"}), [a, b]) == (False, "not answered")


def test_a_passage_is_what_the_model_was_shown():
    p = sp.passages([dict(HITS[0])])[0]
    assert p["n"] == 1 and p["text"] == HITS[0]["content"] and p["from"]


def pool():
    return {"s2": {f"q{i:02d}": [["s2-v4", 5], ["s2-v4", 6], ["s2-v5", 1], ["s2-v5", 2]][: 1 + i % 4] for i in range(60)},
            "agent": {f"a{i:02d}": [["agent-v4", 1], ["agent-v5", 1]] for i in range(30)}}


def test_the_sample_is_fixed_by_its_seed_and_drawn_by_question():
    p = pool()
    one, again, other = ss.draw(p, 7, 60), ss.draw(p, 7, 60), ss.draw(p, 8, 60)
    assert one == again and one != other
    for name, chosen in one.items():
        assert all(chosen[q] == sorted(p[name][q]) for q in chosen), "every judgeable item of a chosen question"
    total = sum(len(v) for x in p.values() for v in x.values())
    for name, chosen in one.items():
        share = round(60 * sum(len(v) for v in p[name].values()) / total)
        got = sum(len(v) for v in chosen.values())
        assert share <= got < share + 4, (name, got, share)


def test_the_committed_sample_is_the_draw_from_the_committed_files():
    committed = json.loads((EVAL / "s6-step5-sample.json").read_text(encoding="utf-8"))
    passages = json.loads((EVAL / "s6-step5-passages.json").read_text(encoding="utf-8"))
    agent = {k: json.loads((EVAL / f).read_text(encoding="utf-8"))["turns"] for k, f in ss.AGENT_RUNS.items()}
    assert committed["seed"] == ss.SEED == 20261115 and committed["target"] == 150
    assert committed["sample"] == ss.draw(ss.pools(passages, agent))
    assert committed["items"] == {"s2": 103, "agent": 48}


class Store:
    def search(self, mentorship_id, viewer_id, query, k=4, rerank=None):
        return [dict(h) for h in HITS[:k]]


def test_a_saved_answer_keeps_the_text_each_source_gave_the_model():
    import evaluate_answers as ea

    entry = ea.ask(ea.Recording(Store()), ScriptedProvider("A webhook handler retries five times [1]."),
                   {"id": "x-01", "question": "How many retries?"})
    assert entry["result"]["status"] == "answered"
    assert [s["text"] for s in entry["sources"]] == [h["content"] for h in HITS]
    assert all(s["from"] for s in entry["sources"])


# ------------------------------------------------------------------ grading (eval/s6_grade.py)
import s6_grade as sg  # noqa: E402
import judge  # noqa: E402


def test_every_sampled_item_reaches_the_judge_with_the_text_it_was_given():
    all_items = sg.items()
    assert len(all_items) == 151 and len({i["key"] for i in all_items}) == 151
    assert sum(i["key"].startswith("s2|") for i in all_items) == 103
    for i in all_items:
        assert i["question"] and i["answer"] and i["sources"], i["key"]
        assert all(s["title"] and s["text"].strip() for s in i["sources"]), i["key"]


def fake_judge(outcomes):
    """Stands in for judge.judge_answer: outcomes[n] is "ok", "refused" or "wrong" for the n-th call."""
    calls = []

    def judge_answer(question, answer, sources, provider, *, run="1", cache=None):
        o = outcomes[len(calls)] if len(calls) < len(outcomes) else "ok"
        calls.append(run)
        v = judge.Verdict(attempts=1, tokens_in=900, tokens_out=100)
        if o == "ok":
            v.claims = [{"quote": "x", "verdict": "supported"}]
            v.parts = [{"part": "x", "status": "answered"}]
        else:
            v.no_verdict = "provider: rate_limited" if o == "refused" else "a quote is not in the answer"
        return v
    return judge_answer, calls


def test_grading_stops_short_of_the_days_tokens_and_resumes_the_next_day(monkeypatch):
    items = [{"key": f"s2|v|1|q{i}", "question": "q", "answer": "a", "sources": [{"title": "t", "text": "x"}]} for i in range(5)]
    f, calls = fake_judge([])
    monkeypatch.setattr(judge, "judge_answer", f)
    monkeypatch.setattr(sg, "DAY_TOKENS", 2500)  # 1,000 tokens a call: the fourth call would pass it
    state, saves = {}, []
    assert sg.grade(None, items, state, saves.append, day=lambda: "2026-11-16") == "day"
    assert len(calls) == 3 and sg.spent_today(state, "2026-11-16") == 3000
    assert sg.grade(None, items, state, saves.append, day=lambda: "2026-11-17") == "done"
    assert len(calls) == 5, "only what was left is asked"
    assert len(set(calls)) == 5 and all(r.startswith("step5-s2|v|1|q") for r in calls), "its own cache run label per item"


def test_a_refused_call_is_asked_again_and_a_wrong_reply_is_not(monkeypatch):
    items = [{"key": f"agent|v|1|a{i}", "question": "q", "answer": "a", "sources": [{"title": "t", "text": "x"}]} for i in range(3)]
    f, calls = fake_judge(["refused", "wrong", "ok", "refused", "refused", "refused"])
    monkeypatch.setattr(judge, "judge_answer", f)
    state = {}
    # a0 refused three times over three passes: still refused at the end; a1 "no verdict", asked once.
    assert sg.grade(None, items, state, lambda s: None, day=lambda: "d") == "refused"
    assert [r.rsplit("|", 1)[1] for r in calls] == ["a0", "a1", "a2", "a0", "a0"]
    assert state["agent|v|1|a1"]["no_verdict"] == "a quote is not in the answer"


def test_grading_needs_the_live_flag(monkeypatch):
    monkeypatch.delenv("AI_LIVE_SMOKE", raising=False)
    import pytest
    with pytest.raises(SystemExit, match="AI_LIVE_SMOKE"):
        sg.main()

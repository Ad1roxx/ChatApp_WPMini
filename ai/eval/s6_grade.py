"""S6 Step 5: the judge grades the fixed sample (s6-step5-rule.txt, CHANGED 2026-11-15; BUILD_NOTES Entry 168).

    AI_LIVE_SMOKE=1 .venv/Scripts/python.exe eval/s6_grade.py         # Groq only; resumable
    bash eval/resume/s6_step5_grade.sh                                # the same, day after day, one copy only

qwen/qwen3.8-27b (judge-v2) judges each of the 151 items in eval/s6-step5-sample.json once: S2 answers with the
passages rebuilt in s6-step5-passages.json, agent answers with the text of each tool result they were given.
Saved item by item (in eval/.locks/ until every item is judged, then eval/s6-step5-grades.json) with the UTC day each call was made, so that a day's tokens are
counted against qwen's 200K a day and the run stops short of it and resumes later. A call the provider refused is
asked again, up to three passes; a reply the judge got wrong is "no verdict" and is not asked again.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import judge  # noqa: E402
from s6_sample import AGENT_RUNS  # noqa: E402

MODEL = "qwen/qwen3.8-27b"  # the judge, trusted under s6-judge2-threshold.txt (LOWERED)
DAY_TOKENS = 190_000  # stop short of Groq's 200K a day for this model, as the calibration did
SAMPLE = HERE / "s6-step5-sample.json"
PASSAGES = HERE / "s6-step5-passages.json"
# Written while grading in a git-ignored folder, so a push in the meantime sees a clean tree; copied to
# eval/s6-step5-grades.json, the committed result, once every item is judged.
GRADES = HERE / ".locks" / "s6-step5-grades.json"
RESULT = HERE / "s6-step5-grades.json"


def key(kind: str, version: str, run: int, qid: str) -> str:
    return f"{kind}|{version}|{run}|{qid}"


def items() -> list[dict]:
    """Every sampled item with what the judge reads: the question, the answer and its sources."""
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))["sample"]
    passages = json.loads(PASSAGES.read_text(encoding="utf-8"))["runs"]
    agent = {k: json.loads((HERE / f).read_text(encoding="utf-8"))["turns"] for k, f in AGENT_RUNS.items()}
    out = []
    for qid, runs in sample["s2"].items():
        for version, n in runs:
            e = passages[f"{version} run {n}"]["kept"][qid]
            out.append({"key": key("s2", version, n, qid), "question": e["question"], "answer": e["answer"],
                        "sources": [{"title": p["from"], "text": p["text"]} for p in e["passages"]]})
    for qid, runs in sample["agent"].items():
        for version, n in runs:
            t = agent[(version, n)][qid]
            out.append({"key": key("agent", version, n, qid), "question": t["question"], "answer": t.get("shown") or t["answer"],
                        "sources": [{"title": c["name"], "text": c.get("result_text") or ""} for c in t.get("model_calls", [])]})
    return out


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def spent_today(state: dict, day: str) -> int:
    return sum(v["tokens_in"] + v["tokens_out"] for v in state.values() if v.get("day") == day)


def todo(all_items: list[dict], state: dict) -> list[dict]:
    return [i for i in all_items if i["key"] not in state or (state[i["key"]].get("no_verdict") or "").startswith("provider")]


def grade(provider, all_items: list[dict], state: dict, save, day=today) -> str:
    """Judges what is left, up to three passes. Returns why it stopped: "done", "day" or "refused"."""
    for _ in range(3):
        left = todo(all_items, state)
        if not left:
            return "done"
        for item in left:
            d = day()
            if spent_today(state, d) > DAY_TOKENS:
                return "day"
            v = judge.judge_answer(item["question"], item["answer"], item["sources"], provider, run=f"step5-{item['key']}")
            state[item["key"]] = {"day": d, "completeness": v.completeness, "worst": v.worst, "claims": v.claims, "parts": v.parts,
                                  "no_verdict": v.no_verdict, "attempts": v.attempts, "tokens_in": v.tokens_in, "tokens_out": v.tokens_out}
            save(state)
            print(f"{item['key']}: {v.completeness} / {v.worst} ({v.tokens_in + v.tokens_out} tokens)", flush=True)
    return "done" if not todo(all_items, state) else "refused"


def main() -> None:
    if os.getenv("AI_LIVE_SMOKE") != "1":
        raise SystemExit("live provider calls: set AI_LIVE_SMOKE=1")
    state = json.loads(GRADES.read_text(encoding="utf-8")) if GRADES.exists() else {}
    all_items = items()

    def save(s):
        GRADES.write_text(json.dumps(s, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    why = grade(judge.build_judge(MODEL), all_items, state, save)
    print(f"stopped: {why}; {len(all_items) - len(todo(all_items, state))} of {len(all_items)} judged; "
          f"tokens today {spent_today(state, today())}")
    if why == "done":
        RESULT.write_text(GRADES.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"every item judged: copied to {RESULT.name}")
    sys.exit({"done": 0, "day": 3, "refused": 4}[why])


if __name__ == "__main__":
    main()

"""R8 once end to end, as the demo will show it (the human, 2026-11-29; BUILD_NOTES Entry 175). No pass bar.

    AI_LIVE_SMOKE=1 .venv/Scripts/python.exe eval/s8_r8_end_to_end.py        # Gemini: extraction, then verdicts

Until this, S8's verdicts were only ever measured against the labelled checklist (s8_eval.run_case gives the
verdict pass the labels' criteria, never the extracted ones). Here the extraction the product ships runs first, and
the verdicts are given on the criteria it extracted, as a mentor confirming them unchanged would get. Each label is
shown beside the extracted criterion it pairs with (s8_eval's own matching) and that criterion's verdict.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import s8_eval  # noqa: E402

OUT = HERE / "s8-r8-end-to-end.json"
REPORT = HERE / "s8-r8-end-to-end.txt"


def run() -> dict:
    import coverage
    import criteria

    provider = s8_eval.Paced(criteria.coverage_provider())
    case = next(c for c in s8_eval.load_cases() if c["id"] == "R8")
    rubric_chunks, files = s8_eval.case_files(case)
    path, content_type = s8_eval.rubric_file(case)
    extracted = criteria.extract(criteria.rubric_sections(rubric_chunks, path.read_bytes(), content_type), provider)
    checklist = [{"id": f"k{i}", "text": c["sourceText"], "marks": c.get("marks")}
                 for i, c in enumerate(extracted["criteria"], start=1)]
    result = coverage.assess(checklist, case["submission"].get("text") or "", files, provider) if checklist else {
        "verdicts": [], "calls": 0}
    out = {"extraction": extracted, "checklist": checklist, "result": result}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return out


def report(out: dict) -> str:
    labels = json.loads(s8_eval.LABELS.read_text(encoding="utf-8"))["cases"]["R8"]
    hand = [c["text"] for c in labels["checklist"]]
    ext = [c["text"] for c in out["checklist"]]
    verdict = {v["criterionId"]: v for v in out["result"]["verdicts"]}
    pairs = sorted(s8_eval._pairs(hand, ext), reverse=True)
    used_h, used_e, paired = set(), set(), {}
    for _, i, j in pairs:
        if i not in used_h and j not in used_e:
            used_h.add(i)
            used_e.add(j)
            paired[i] = j
    lines = ["R8 end to end (eval/s8_r8_end_to_end.py): the shipped extraction "
             f"({out['extraction'].get('promptVersion')}), then verdicts on what it extracted. One Gemini run; no pass bar.",
             f"extracted {len(ext)} criteria; {len(paired)} of the 11 labels pair with one; "
             f"calls: extraction {out['extraction']['calls']}, verdicts {out['result'].get('calls', 0)}", ""]
    for i, c in enumerate(labels["checklist"]):
        lab = labels["verdicts"][c["id"]]["label"]
        if i in paired:
            k = f"k{paired[i] + 1}"
            v = verdict.get(k, {})
            lines.append(f"  {c['text']}: label {lab}; extracted as \"{ext[paired[i]]}\"; said {v.get('label', 'no verdict')}"
                         + (f" ({v['reasonText']})" if v.get("reasonText") else ""))
        else:
            lines.append(f"  {c['text']}: label {lab}; not extracted, so never assessed")
    for j, e in enumerate(ext):
        if j not in used_e:
            v = verdict.get(f"k{j + 1}", {})
            lines.append(f"  extra, matching no label: \"{e}\"; said {v.get('label', 'no verdict')}")
    text = "\n".join(lines) + "\n"
    REPORT.write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    if "--report" in sys.argv:
        print(report(json.loads(OUT.read_text(encoding="utf-8"))))
    else:
        if os.getenv("AI_LIVE_SMOKE") != "1":
            raise SystemExit("live provider calls: set AI_LIVE_SMOKE=1")
        print(report(run()))

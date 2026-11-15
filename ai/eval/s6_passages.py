"""S6 Step 5: the passages each saved S2 answer was given, rebuilt from chatapp_eval (BUILD_NOTES Entry 168).

The S2 runs saved each cited source by title and heading only, not the text the model read, and the judge
needs the text. So, as the human decided (2026-11-15): rebuild the evaluation index as the runs did, run
the search again for each question exactly as answer() runs it, and keep a saved answer only if the search
returns the same sources, in the same order, as the answer recorded. The rest are dropped and counted.
The agent's runs need no rebuild: each tool call saved the text the model was given (`result_text`).

    .venv/Scripts/python.exe eval/s6_passages.py      # needs Atlas (27018); no provider calls

Writes eval/s6-step5-passages.json: for each S2 run, the kept answers with their passages, and the dropped
ids with the reason. Synthetic data only (chatapp_eval).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from answer import describe, search_query  # noqa: E402
from config import CHUNK_BUDGET_TOKENS  # noqa: E402
from evaluate import ADITYA, M1, build_index, fixture  # noqa: E402
from evaluate_answers import CACHE, fixture_parties  # noqa: E402

OUT = HERE / "s6-step5-passages.json"
# The runs s6-step5-rule.txt compares: s2-v5 runs 1, 2 against s2-v4 runs 5, 6 (reranker on).
RUNS = {
    ("s2-v4", 5): "s2-v4--gemini--gemini-3.5-flash-lite--rerank--run5.jsonl",
    ("s2-v4", 6): "s2-v4--gemini--gemini-3.5-flash-lite--rerank--run6.jsonl",
    ("s2-v5", 1): "s2-v5--gemini--gemini-3.5-flash-lite--rerank.jsonl",
    ("s2-v5", 2): "s2-v5--gemini--gemini-3.5-flash-lite--rerank--run2.jsonl",
}


def recorded(entry: dict) -> list[tuple]:
    return [(s.get("title"), s.get("heading")) for s in entry["sources"]]


def found(hits: list[dict]) -> list[tuple]:
    return [(h.get("title"), h.get("heading")) for h in hits]


def compare(entry: dict, hits: list[dict]) -> tuple[bool, str]:
    """Kept only when the search gives back exactly the recorded sources, in order."""
    if entry["result"].get("status") != "answered":
        return False, "not answered"
    if recorded(entry) != found(hits):
        return False, "search now returns different sources"
    return True, "same sources"


def passages(hits: list[dict]) -> list[dict]:
    """What the model was shown for each source (answer.build_prompt): its description and its content."""
    return [{"n": i, "title": h.get("title"), "heading": h.get("heading"), "from": describe(h), "text": h.get("content", "")}
            for i, h in enumerate(hits, start=1)]


def load(name: str) -> list[dict]:
    return [json.loads(x) for x in (CACHE / name).read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> None:
    store, records = fixture()
    parties = fixture_parties(records)
    store.ensure_vector_index()
    print("index:", build_index(store, records, CHUNK_BUDGET_TOKENS), "chunks")
    searched: dict[str, list[dict]] = {}
    out = {"about": __doc__.strip().splitlines()[0], "runs": {}}
    for (version, run), name in RUNS.items():
        kept, dropped = {}, {}
        for entry in load(name):
            q = entry["question"]
            if q not in searched:
                searched[q] = store.search(M1, ADITYA, search_query(q, parties), rerank=True)
            ok, why = compare(entry, searched[q])
            if ok:
                kept[entry["id"]] = {"question": q, "answer": entry["result"]["answer"], "passages": passages(searched[q])}
            else:
                dropped[entry["id"]] = why
        out["runs"][f"{version} run {run}"] = {"kept": kept, "dropped": dropped}
        reasons = {}
        for why in dropped.values():
            reasons[why] = reasons.get(why, 0) + 1
        print(f"{version} run {run}: kept {len(kept)}, dropped {len(dropped)} {reasons}")
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

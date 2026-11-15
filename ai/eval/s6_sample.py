"""S6 Step 5: the fixed random sample the judge grades (the human's decision, 2026-11-15; BUILD_NOTES Entry 168).

About 150 items, drawn before any grading with a recorded seed, and committed. An item is one answered turn of one run.
The sample is drawn by question, not by item, so that each version is judged on the same questions in each of its
two runs: s2-v5 runs 1, 2 against s2-v4 runs 5, 6 (kept answers from s6-step5-passages.json), and agent-v5 runs 1, 2
against agent-v4 runs 1, 2 (answered turns). Questions are taken in the seeded order until each set reaches its share
of 150, in proportion to its pool.

    .venv/Scripts/python.exe eval/s6_sample.py        # no provider calls

Writes eval/s6-step5-sample.json.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 20261115
TARGET = 150
OUT = HERE / "s6-step5-sample.json"
AGENT_RUNS = {("agent-v4", 1): "s4-agent-v4-run1.json", ("agent-v4", 2): "s4-agent-v4-run2.json",
              ("agent-v5", 1): "s4-agent-v5-run1.json", ("agent-v5", 2): "s4-agent-v5-run2.json"}


def pools(passages: dict, agent: dict) -> dict:
    """set -> question id -> the items (version, run) that can be judged for it."""
    out = {"s2": {}, "agent": {}}
    for name, run in passages["runs"].items():
        version, n = name.split(" run ")
        for qid in run["kept"]:
            out["s2"].setdefault(qid, []).append([version, int(n)])
    for (version, n), turns in agent.items():
        for qid, t in turns.items():
            if t.get("status") == "answered":
                out["agent"].setdefault(qid, []).append([version, n])
    return out


def draw(pool: dict, seed: int = SEED, target: int = TARGET) -> dict:
    total = sum(len(v) for p in pool.values() for v in p.values())
    rng = random.Random(seed)
    chosen = {}
    for name in sorted(pool):
        share = round(target * sum(len(v) for v in pool[name].values()) / total)
        order = sorted(pool[name])
        rng.shuffle(order)
        picked, count = [], 0
        for qid in order:
            if count >= share:
                break
            picked.append(qid)
            count += len(pool[name][qid])
        chosen[name] = {qid: sorted(pool[name][qid]) for qid in sorted(picked)}
    return chosen


def main() -> None:
    passages = json.loads((HERE / "s6-step5-passages.json").read_text(encoding="utf-8"))
    agent = {k: json.loads((HERE / f).read_text(encoding="utf-8"))["turns"] for k, f in AGENT_RUNS.items()}
    pool = pools(passages, agent)
    chosen = draw(pool)
    n = {k: sum(len(v) for v in c.values()) for k, c in chosen.items()}
    out = {"about": __doc__.strip().splitlines()[0], "seed": SEED, "target": TARGET,
           "pool": {k: {"questions": len(p), "items": sum(len(v) for v in p.values())} for k, p in pool.items()},
           "items": n, "sample": chosen}
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"pool": out["pool"], "items": n, "questions": {k: len(c) for k, c in chosen.items()}}))


if __name__ == "__main__":
    main()

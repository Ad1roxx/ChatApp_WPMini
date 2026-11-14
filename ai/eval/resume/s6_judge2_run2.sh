#!/usr/bin/env bash
# S6 Step 3, second calibration: run 2 for both judge models, made again by the human's ruling
# (s6-judge2-threshold.txt, RULED 2026-11-14; BUILD_NOTES Entry 160). Groq only. Run from ai/:
#
#     bash eval/resume/s6_judge2_run2.sh ["2026-11-14 23:50"]     # optional: do not start before this UTC time
#
# One process per model, one after the other, a fresh call for every item, paced by calibrate_judge.py.
# It can be started again after a stop: items already judged in THIS rerun are kept, and only provider
# refusals are asked again. The log is eval/.locks/s6-judge2-run2.log.

# One copy only. A second start, while this is running, is refused (eval/single_instance.py).
if [ "${1:-}" != "--locked" ]; then
  exec .venv/Scripts/python.exe eval/single_instance.py s6-judge2-run2 -- bash "$0" --locked "$@"
fi
shift

L="eval/.locks/s6-judge2-run2.log"
PY=".venv/Scripts/python.exe"
MODELS="qwen/qwen3.8-27b openai/gpt-oss-120b"
export AI_LIVE_SMOKE=1
say() { echo "=== $* $(date -u +%FT%H:%MZ)" >> "$L"; }

say "START pid $$"
if [ -n "${1:-}" ]; then
  target=$(date -u -d "$1" +%s) || { say "bad start time: $1"; exit 2; }
  say "WAITING until $1 UTC"
  until [ "$(date -u +%s)" -ge "$target" ]; do sleep 60; done
fi

# A fresh call for every item: the run-2 verdicts in the judge cache are from the run 2s that were set
# aside, and would be read back instead of asking. Moved aside once, before the first item of this
# rerun; never on a later start, when the cache holds this rerun's own verdicts.
if ! ls eval/s6-judge2-*-run2.json >/dev/null 2>&1; then
  "$PY" - >> "$L" 2>&1 <<'PYEOF'
import json, shutil, sys
sys.path.insert(0, ".")
import judge
data = json.load(open("eval/s6-calibration2-set.json", encoding="utf-8"))
items = [(c["question"], c["claim"], c["sources"]) for c in data["claims"]] + [(a["question"], a["answer"], a["sources"]) for a in data["answers"]]
aside = judge.CACHE / "aside-run2-two-copies-2026-11-13"
aside.mkdir(parents=True, exist_ok=True)
for model in judge.JUDGE_MODELS:
    moved = 0
    for question, text, sources in items:
        path = judge.CACHE / (judge.cache_key(question, text, sources, model, "2") + ".json")
        if path.exists():
            shutil.move(str(path), str(aside / path.name))
            moved += 1
    print(f"cache: {moved} of {len(items)} run-2 verdicts of {model} moved aside; none left to read back")
PYEOF
else
  say "run-2 files of this rerun exist: continuing it, cache left as it is"
fi

left() { "$PY" -c "
import json, glob
n = 0
for p in glob.glob('eval/s6-judge2-*-run2.json'):
    n += sum(1 for v in json.load(open(p, encoding='utf-8')).values() if (v['no_verdict'] or '').startswith('provider'))
print(n)"; }
judged() { "$PY" -c "
import json, glob
print(' '.join(str(len(json.load(open(p, encoding='utf-8')))) for p in sorted(glob.glob('eval/s6-judge2-*-run2.json'))))"; }

for pass in 1 2 3 4; do
  for model in $MODELS; do
    say "RUN 2 $model (pass $pass)"
    timeout 5400 "$PY" eval/calibrate_judge.py --set 2 --model "$model" --run 2 </dev/null >> "$L" 2>&1
    say "END $model exit $?"
  done
  say "judged per file: $(judged); provider refusals left: $(left)"
  [ "$(judged)" = "62 62" ] && [ "$(left)" = "0" ] && break
  [ "$pass" = "4" ] && break
  say "not finished: waiting 2 hours for the provider's quota"
  sleep 7200
done

"$PY" eval/calibrate_judge.py --set 2 --report </dev/null >> "$L" 2>&1
say "DONE judged per file: $(judged); provider refusals left: $(left)"

#!/usr/bin/env bash
# An S8 evaluation, run to the end across Gemini's daily quota. Gemini only. Run from ai/:
#
#     bash eval/resume/s8_eval_runs.sh <tag> "--run 1" "--run 2" "--local"
#
# Each step is eval/s8_eval.py with --tag <tag>. A step the quota stops part-way is finished after the
# next reset (08:05 UTC), up to three attempts; s8_eval.py keeps the cases already done. Then both
# reports. The log is eval/.locks/s8-eval-<tag>.log.

# One copy only. A second start, while this is running, is refused (eval/single_instance.py).
if [ "${1:-}" != "--locked" ]; then
  exec .venv/Scripts/python.exe eval/single_instance.py s8-eval -- bash "$0" --locked "$@"
fi
shift

TAG="${1:?usage: s8_eval_runs.sh <tag> <step>...}"
shift
L="eval/.locks/s8-eval-$TAG.log"
PY=".venv/Scripts/python.exe"
export AI_LIVE_SMOKE=1
say() { echo "=== $* $(date -u +%FT%H:%MZ)" >> "$L"; }
quota() { "$PY" -c "
import json, time, providers
c = json.load(open('.llm-usage.json'))['calls']; now = time.time()
print('QUOTA', sum(1 for t in c if t >= providers.pacific_day_start(now)), 'of 480 used', time.strftime('%H:%MZ', time.gmtime()))" >> "$L" 2>&1; }
wait_for_reset() {
  local target; target=$(date -u -d "$(date -u +%F) 08:05" +%s)
  [ "$(date -u +%s)" -ge "$target" ] && target=$((target + 86400))
  say "WAITING for Gemini's reset until $(date -u -d @$target +%FT%H:%MZ)"
  until [ "$(date -u +%s)" -ge "$target" ]; do sleep 60; done
}

say "START pid $$ tag $TAG"
quota
for step in "$@"; do
  for attempt in 1 2 3; do
    say "START s8_eval $step (attempt $attempt)"
    out=$(timeout 7200 "$PY" eval/s8_eval.py --tag "$TAG" $step </dev/null 2>&1 | grep -av "Loading weights\|HF Hub\|HF_TOKEN\|pymupdf_layout")
    echo "$out" >> "$L"
    say "END s8_eval $step"
    echo "$out" | grep -q "not finished" || break
    quota; wait_for_reset; quota
  done
done
"$PY" eval/s8_eval.py --tag "$TAG" --report </dev/null >> "$L" 2>&1
"$PY" eval/s8_eval.py --tag "$TAG" --report --local </dev/null >> "$L" 2>&1
quota
say "DONE"

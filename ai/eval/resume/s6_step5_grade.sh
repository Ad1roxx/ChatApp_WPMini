#!/usr/bin/env bash
# S6 Step 5: the judge grades the fixed sample, day after day until done (s6-step5-rule.txt, CHANGED 2026-11-15;
# BUILD_NOTES Entry 168). Groq only, qwen/qwen3.8-27b. Run from ai/:
#
#     bash eval/resume/s6_step5_grade.sh
#
# Each pass judges what is left until the day's tokens are near qwen's 200K, then waits 2 hours and tries again;
# s6_grade.py counts tokens per UTC day. At most 12 passes (about a day of waiting in all). The log is
# eval/.locks/s6-step5-grade.log.

# One copy only. A second start, while this is running, is refused (eval/single_instance.py).
if [ "${1:-}" != "--locked" ]; then
  exec .venv/Scripts/python.exe eval/single_instance.py s6-step5-grade -- bash "$0" --locked "$@"
fi
shift

L="eval/.locks/s6-step5-grade.log"
export AI_LIVE_SMOKE=1
say() { echo "=== $* $(date -u +%FT%H:%MZ)" >> "$L"; }
say "START pid $$"
for pass in $(seq 1 12); do
  timeout 14400 .venv/Scripts/python.exe eval/s6_grade.py </dev/null >> "$L" 2>&1
  code=$?
  say "pass $pass exit $code"
  [ "$code" = "0" ] && { say "DONE"; exit 0; }
  [ "$pass" = "12" ] && break
  say "waiting 2 hours (exit 3: the day's tokens; 4: provider refusals)"
  sleep 7200
done
say "STOPPED after 12 passes, not finished"
exit 1

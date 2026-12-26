#!/usr/bin/env bash
# Run the golden set and publish only what may be public (Day 27). Used by weekly-golden.yml, from backend/.
#
#   weekly-golden.sh <label>
#
# This repo's logs are public and the corpus isn't. The run's own lines hold ids and numbers, but a traceback can
# quote course text (a database error prints the chunk it was inserting), so the output goes to a file on the runner
# and only lines of a known shape are printed. The file is never uploaded: to see an error in full, repeat the run
# locally.
#
# Exit code = the eval's: 0 pass, 3 below the gate, 2 incomplete, anything else a crash.
set -euo pipefail

label="$1"
log=$(mktemp)

code=0
python -m eval.golden run --config baseline --replicas 1 --langfuse --fail-on-gate --label "$label" \
  > "$log" 2>&1 || code=$?

# An item's error text comes from Gemini or a library, so it is cut, here and in the report's last table.
grep -aE '^(\[[0-9]+/[0-9]+\] gs-[0-9]+ |judge API calls [0-9]+; |Langfuse experiment |ran but not recorded in Langfuse: )' "$log" \
  | sed -E 's/  ERROR .*/  ERROR/' || true

summary="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
for report in eval/results/*-golden-baseline-"$label".md; do
  if [ -f "$report" ]; then
    sed -E 's/ — (generation|judge): .*$/ — error |/' "$report" \
      | awk '/^## Per item/ { table = 1 } !table || /^(\||#|Errors: |$)/' >> "$summary"
  fi
done

case "$code" in
  0) echo "Golden run passed the gate (1 judge pass: screening)." ;;
  2) echo "::error title=Golden run::Incomplete: the daily quota ran out or an item has no verdict. Not a quality result; run it again after the quota resets." ;;
  3) echo "::error title=Golden run::Below the gate at 1 judge pass. Repeat locally with --replicas 3 before acting (docs/runbooks/deploy.md, Evals in CI)." ;;
  *)
    # These three print our own messages (file names, setup), which are safe and say what to fix.
    reason=$(grep -aE '^([a-z_]+\.)*(CorpusError|EvalDatabaseError|ProductionKeyError): ' "$log" | tail -n 1 || true)
    if [ -z "$reason" ]; then reason=$(grep -aoE '^([A-Za-z_]+\.)*[A-Za-z_]*(Error|Exception|Failure): ' "$log" | tail -n 1 || true); fi
    echo "::error title=Golden run::Stopped with exit code $code. ${reason:-No exception name in the log.} The full log isn't published; repeat it locally."
    ;;
esac
exit "$code"

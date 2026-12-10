#!/usr/bin/env bash
# Open, update or close the `deploy-check` issue for one check (Day 22, Decision 2B).
# Used by post-deploy.yml and release.yml. Needs GH_TOKEN (issues: write) and GH_REPO.
#
#   deploy-check-issue.sh <title> <job result> <commit> <run url>
#
# failure   → comment on the open issue with this title, or open one
# success   → close the open issue with this title (only a check that ran and passed gets here)
# cancelled → a warning in the run, the issue is unchanged (superseded or timed out)
# skipped   → nothing
set -euo pipefail

title="$1"
result="$2"
commit="${3:0:7}"
run_url="$4"

gh label create deploy-check --color B60205 --description "A post-deploy or release check failed" --force >/dev/null

open=$(gh issue list --label deploy-check --state open --search "\"${title}\" in:title" \
  --json number,title --jq "map(select(.title == \"${title}\")) | .[0].number // empty")

case "$result" in
  failure)
    body="Failed for commit ${commit}. Run: ${run_url}. What to do: docs/runbooks/deploy.md."
    if [ -n "$open" ]; then
      gh issue comment "$open" --body "Failed again. ${body}"
    else
      gh issue create --title "$title" --label deploy-check --body "$body"
    fi
    ;;
  success)
    if [ -n "$open" ]; then
      gh issue close "$open" --comment "Passed for commit ${commit}: ${run_url}"
    fi
    ;;
  cancelled)
    echo "::warning::'${title}' check was cancelled (superseded or timed out); the issue is unchanged. ${run_url}"
    ;;
  skipped) ;;
  *)
    echo "::error::unknown job result '${result}' for '${title}'"
    exit 1
    ;;
esac

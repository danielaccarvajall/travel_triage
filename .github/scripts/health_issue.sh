#!/usr/bin/env bash
# Open, update or close a GitHub issue that tracks one kind of problem.
#
# Usage: health_issue.sh <label> <title> <problem|ok> [body-file]
#
# * problem: if an open issue with <label> exists, add a comment; otherwise
#   open one and assign it to the repository owner (GitHub then e-mails them).
# * ok: if an open issue with <label> exists, comment "recovered" and close it.
#
# Only public run information (source names, times, error messages from the
# public websites) is ever written. The collector never handles patient data.
set -euo pipefail

label="$1"; title="$2"; state="$3"; body_file="${4:-}"
run_url="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID}"

gh label create "$label" --color B60205 --description "Automatic monitoring alert" 2>/dev/null || true
open_issue=$(gh issue list --label "$label" --state open --json number --jq '.[0].number // empty')

if [ "$state" = "problem" ]; then
  body=$( { [ -n "$body_file" ] && [ -f "$body_file" ] && cat "$body_file"; echo; echo "Run: $run_url"; } )
  if [ -n "$open_issue" ]; then
    gh issue comment "$open_issue" --body "Still failing.

$body"
  else
    gh issue create --title "$title" --label "$label" --assignee "$GITHUB_REPOSITORY_OWNER" --body "$body

This issue was opened automatically and will close itself when the problem is gone."
  fi
elif [ -n "$open_issue" ]; then
  gh issue close "$open_issue" --comment "Recovered: the check passed again. Run: $run_url"
fi

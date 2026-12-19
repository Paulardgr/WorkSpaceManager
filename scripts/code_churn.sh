#!/usr/bin/env bash
set -euo pipefail
SINCE="${1:-30 days ago}"
mkdir -p artifacts
LC_ALL=C git log --since="$SINCE" --numstat --pretty=format:"" \
  | awk -v since="$SINCE" 'NF==3 {add+=$1; del+=$2} END {
      printf "{\"since\":\"%s\",\"added\":%d,\"deleted\":%d,\"churn\":%d}\n", since, add+0, del+0, (add+del)+0
    }' > artifacts/code-churn.json
cat artifacts/code-churn.json

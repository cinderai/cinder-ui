#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
rules="$here/.github/rulesets/main-pr-only.json"
repo="${1:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"
name=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$rules")

id=$(gh api "repos/$repo/rulesets" --jq ".[] | select(.name == \"$name\") | .id" 2>/dev/null | head -n1 || true)
[[ "$id" =~ ^[0-9]+$ ]] || id=""

if [ -n "$id" ]; then
    echo "updating ruleset $name ($id) on $repo"
    gh api -X PUT "repos/$repo/rulesets/$id" --input "$rules" --jq '"ruleset \(.id) \(.enforcement)"'
else
    echo "creating ruleset $name on $repo"
    gh api -X POST "repos/$repo/rulesets" --input "$rules" --jq '"ruleset \(.id) \(.enforcement)"'
fi

#!/usr/bin/env bash
# Print SO Claus's system prompt, or with `first` the opening line.
#
# There are several ```text blocks in the README now, so taking "the first fenced
# block" rather than "every fenced block" matters: a sed range picks up all of them
# and pastes the alternates into the prompt.
#
#   scripts/prompt.sh         | pbcopy    # the system prompt
#   scripts/prompt.sh first   | pbcopy    # the First message field
set -uo pipefail
readme="$(dirname "$0")/../orchestrator/ui/README.md"
want=$([[ "${1:-}" == "first" ]] && echo 2 || echo 1)
awk -v want="$want" '
  /^```text$/ { n++; if (n == want) inside = 1; next }
  /^```$/     { if (inside) exit }
  inside      { print }
' "$readme"

#!/usr/bin/env bash
# A pipeline run must not see the hooks: same store before and after, answer exactly as asked.
set -euo pipefail
D="$(mktemp -d)"; cd "$D"
sid="$(python3 -c 'import uuid; print(uuid.uuid4())')"
out="$(env $(env | grep -E '^(CLAUDE|PROGRESS)' | cut -d= -f1 | grep -v CLAUDE_CONFIG_DIR | sed 's/^/-u /') claude -p "Reply with the single word: pong" --model haiku --session-id "$sid" </dev/null)"
echo "answer: $out"
[ "$(echo "$out" | tail -1 | tr -d '[:space:].' | tr A-Z a-z)" = pong ]      # other plugins may add lines of their own
! grep -qE '▰|▱|proof-of-progress|undeclared|non déclaré' <<<"$out" || { echo "the gauge leaked"; exit 1; }
[ ! -e "$HOME/.claude/progress/sessions/$sid.json" ]
t="$(ls "$HOME"/.claude/projects/*/"$sid".jsonl)"
if grep -q "proof-of-progress is on" "$t"; then echo "the rule leaked into a headless run"; exit 1; fi
echo "no session file, no rule in the transcript ($t)"

#!/usr/bin/env bash
# The skill folder is gone but its hooks are still in the settings: the real CLI must still answer.
set -euo pipefail
D="$(mktemp -d)"; cd "$D"; R="$OLDPWD"
CLAUDE_CONFIG_DIR="$D" python3 "$R/scripts/progress.py" hooks >/dev/null
sed -i "s#proof-of-progress/scripts#proof-of-progress-gone/scripts#g" settings.json
grep -q progress-gone settings.json
out="$(env $(env | grep -E '^(CLAUDE|PROGRESS)' | cut -d= -f1 | grep -v CLAUDE_CONFIG_DIR | sed 's/^/-u /') claude -p "Reply with the single word: pong" --model haiku --settings "$D/settings.json" </dev/null)"
echo "$out" | tail -1 | grep -qi pong && ! grep -qi "blocked by hook" <<<"$out" && echo "script gone, session fine: $(tail -1 <<<"$out")"

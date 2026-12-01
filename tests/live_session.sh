#!/usr/bin/env bash
# A real session, nobody names the skill. The gauge must appear on screen, with a finished or running count.
set -euo pipefail
cd "$(dirname "$0")/.."; D="$(mktemp -d)"
python3 tests/live.py "Fais ces quatre travaux, un par commande, dans $D : 1) ecris a.txt avec les nombres de 1 a 20, un par ligne ; 2) ecris b.txt avec leurs carres ; 3) ecris c.txt avec la somme de b.txt ; 4) relis les trois fichiers et dis-moi la somme." "${1:-240}" '[▰▱]{10}\s*\d+\s*%\s*·\s*\d+/\d+\s*(tâches|tasks)[^\n]*(actif|active)' "$HOME"
test -s "$D/c.txt" && echo "the job itself was done: c.txt = $(cat "$D/c.txt")"

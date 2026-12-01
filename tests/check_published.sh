#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
R=koffih/claude-skill-proof-of-progress
[ "$(gh api repos/$R -q .visibility)" = public ]
[ "$(gh api repos/$R/commits/main -q .sha)" = "$(git rev-parse HEAD)" ]
gh api repos/koffih/claude-skills/contents/skills.tsv -q .content | base64 -d | grep -P '^proof-of-progress\t'
gh api repos/koffih/claude-skills/contents/README.md -q .content | base64 -d | grep -c 'claude-skill-proof-of-progress'
echo "public, main = $(git rev-parse --short HEAD), listed in the catalog"

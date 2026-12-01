# proof-of-progress

A [Claude Code](https://claude.com/claude-code) skill that answers, on every turn and without being asked: **how many tasks, how many done, how long is left, what is waiting on me.**

```
Pay page  ▰▰▰▰▰▱▱▱▱▱ 57 % · 2/4 tasks · 1 proven · active 32 min · left about 20 min, 8 in 10 chance under 1 h 00 · +1 added on the way
now: write tests
waiting on you: server password
```

Sister of [proof-of-done](https://github.com/koffih/claude-skill-proof-of-done): one proves the end, the other measures the way.

## What is different

- **Always there.** A `Stop` hook prints the gauge; the model cannot forget it. Undeclared long work is shown as undeclared.
- **No invented number.** The agent declares tasks and sizes; a script computes counts, percent and times.
- **Honest time.** Waiting for you is not work. Added tasks are shown as added. The forecast is a median and an 80 percent bound, learned from your own past works and testable: `progress.py backtest`.
- **Linked to proofs.** "Done" and "proven" are counted apart; a work cannot close while its proof-of-done verdict is not DONE.
- **Quiet elsewhere.** Headless runs and cron pipelines are untouched. Hook errors never break a session and are listed by `progress.py doctor`.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/koffih/claude-skill-proof-of-progress/main/install.sh | bash
python3 ~/.claude/skills/proof-of-progress/scripts/progress.py hooks     # gauge on every turn (hooks --remove to undo)
python3 ~/.claude/skills/proof-of-progress/scripts/progress.py import ~  # optional: learn from past proof-of-done contracts
```

Python 3.8+, standard library, Linux or macOS. Data stays in `~/.claude/progress`. Method, projects studied and limits: [references/method.md](references/method.md). Tests: `bash tests/run.sh`.

MIT.

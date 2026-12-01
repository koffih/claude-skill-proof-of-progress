---
name: proof-of-progress
description: Shows, for every job and without being asked, how many tasks there are, how many are done (and proven), the percent, the active time spent, how long is left as an honest range, what was added on the way and what waits on the user. A script computes everything and hooks print the gauge at the end of each turn, so it appears even when the agent forgets. Use at the start of any job of three or more steps, when the user asks where things stand, how many tasks remain, how far along or how long it will take. French triggers (ou en est on, avancement du chantier, progression, combien de taches, combien reste t il, combien de temps ca va durer, estimation de duree, barre de progression, metriques du chantier, etat d avancement). Local routing (measures the way; to prove the end result use proof-of-done).
argument-hint: "[show | list | install the hooks]"
---

# Proof of progress

You do not say how far along the work is. A script does, from declared tasks, measured time and past works. Your job is to declare tasks well and to mark them as they really end.

**Request:** $ARGUMENTS

```bash
P="python3 $(ls -d ~/.claude/skills/proof-of-progress .claude/skills/proof-of-progress 2>/dev/null | head -1)/scripts/progress.py"
```

## The rule

```
NO INVENTED NUMBER.
Count, percent, time spent and time left come from the script.
Added work is shown as added. Waiting on the user is not working time.
```

## The moves

1. **Declare, before working**, for any job of three or more steps:
   `$P start "Short title" -t "S: first result" -t "second result [AC1,AC2]" -t "L: big one" --proof DIR`
   Titles in the user's language. One task = one result someone could check, 3 to 12 of them. Size S, M (default), L, XL: relative effort, never minutes. Include the checking, publishing and reporting tasks, they are real work. `[AC1]` and `--proof DIR` link a proof-of-done contract. The first task starts at once.
2. **Mark as it happens**: `$P done T1` the moment the result exists (the next task starts by itself), `$P begin T4` to change order. Do not save them all for the end: the time learned would be vague.
3. **Found more work?** `$P add "new task"`. It shows as added on the way. Do not hide it inside another task.
4. **Blocked on someone**: `$P wait T3 --reason "price to choose"` (`--on name` if not the user). Dropped by the user: `$P drop T5 --reason "..."`.
5. **End**: `$P close`. Refused while tasks are open, or while the linked proof-of-done verdict is not DONE. The duration joins the history and sharpens the next forecast.

A session follows one work at a time (`start --replace` to switch, `use` to come back). Subagents never declare or tick: the main agent does it when they report.

Resuming in another session: `$P list`, then `$P use ID`. A question or a one-step job needs none of this.

## What the user sees

The Stop hook prints, every turn:

```
Pay page  ▰▰▰▰▰▱▱▱▱▱ 57 % · 2/4 tasks · 1 proven · active 32 min · left about 20 min, 8 in 10 chance under 1 h 00 · +1 added on the way
now: write tests
waiting on you: server password
```

Do not copy it into your message: it is already on screen. Use `$P show` when the user asks for the detail.

## Hooks

`$P hooks` installs them in the user settings (other hooks untouched, previous file kept, `--remove` undoes it). They stay silent in headless runs (`claude -p`, SDK, cron), so pipelines are unaffected; `PROGRESS_FORCE=1` opts one in, `PROGRESS_OFF=1` opts one out. `$P doctor` checks the installation and shows swallowed errors. `$P lang fr|en` sets the language.

## The forecast

Learned, not guessed: `$P import ~` reads past proof-of-done contracts and the time really spent on them; every closed work adds to it. `$P backtest` tests the 80 percent bound on that past. Method, sources and limits: [references/method.md](references/method.md). When the range is wide, it is because the past was: do not narrow it in your words.

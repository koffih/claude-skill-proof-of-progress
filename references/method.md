# Method, sources, limits

## What was taken apart

| Project | Kept | Left out |
|---|---|---|
| [claude-hud](https://github.com/jarrodwatts/claude-hud) (MIT) | done/total always visible | depends on the native task tools, which not every session has; no time left |
| [claude-code-mods](https://github.com/GarvitNangru/claude-code-mods) agent-monitor (MIT) | the agent reports steps, the display is not its job | bar moves only if the agent thinks of it, no time left, equal steps |
| [is-it-done-yet-mod](https://github.com/gclbck-crealore/is-it-done-yet-mod) (MIT) | a running task counts for zero | elapsed / done × left counts the user's lunch as work |
| [claude-code-eta](https://github.com/osomahong/claude-code-eta) (MIT) | learning from past sessions, conditioning on time already spent, publishing its own error (55 %) | predicts one turn in tool calls, not a job in tasks |
| [agent-estimation](https://github.com/ZhangHanDong/agent-estimation) (MIT) | never anchor on human time, relative sizes | fixed 3 min per round, risk factors picked by the agent |
| [Epoch](https://github.com/KyaniteLabs/Epoch) (Apache-2.0) | recording forecast against actual | 26 tools, COCOMO: too heavy for a gauge on every turn |
| [squadra](https://github.com/dagoSte/squadra) (MIT) | "no invented percentages", proofs bound to tasks | a whole multi-window protocol |
| [planning-with-files](https://github.com/OthmanAdi/planning-with-files) (MIT) | plan survives the session | checkboxes the agent ticks, no time |

Only their documentation and code were read; no code was copied. What none of them did: link progress to proofs, exclude waiting for the user, show added scope, and test the forecast on the past.

## The numbers

- **Percent**: weight of finished tasks / weight of live tasks (S 0.5, M 1, L 2, XL 4). A running task counts for zero. An added task makes it go down, and the gauge says why (burn-up).
- **Active time**: from the prompt to the end of the turn, while a task is running. Excluded: the user's absence, questions asked to the user, permission prompts. After a turn ends, time is counted only while subagents run, or when a finished background task wakes the agent (capped at 1 h); any other silence is capped at 30 min. Undercounted: what runs right after a permission prompt or a denied question, until the next tool call ends, and the last stretch of a turn when the user types before it ends. Overcounted, up to 30 min: a subagent's permission prompt, a question pending while a parallel tool ends.
- **Time left**: a seeded Monte Carlo. Pace per M task is lognormal across works (a shared factor, so that uncertainty does not average out over tasks), pulled toward this work's own pace as tasks finish, conditioned on how long the running task has already lasted, with scope growth drawn from past works. Shown: the median and the 80 percent bound, rounded.
- **Calibration**: both values are multiplied by a factor measured on past works (conformal order statistic, pulled toward 1 when learned on few works, sliding from start to midway). After ten works measured by this tool, they replace the imported ones.

## Sources

Evidence-based scheduling ([Spolsky](https://www.joelonsoftware.com/2007/10/26/evidence-based-scheduling/)), [reference class forecasting](https://en.wikipedia.org/wiki/Reference_class_forecasting), [Monte Carlo without estimates](https://www.infoq.com/articles/noestimates-monte-carlo/), [burn-up](https://www.atlassian.com/agile/project-management/burn-up-chart), [progress indicators](https://www.nngroup.com/articles/progress-indicators/), [Claude Code hooks](https://code.claude.com/docs/en/hooks).

## Limits

- On the 101 works it was built on, the 80 percent bound held 83 % of the time leave-one-out and 95 % at start when learned on the oldest 60 and tested on the newest 41: cautious. Midway, only 11 of those works had tasks measured one by one (10 under the bound): too few to conclude. The median is typically off by a factor of 2 to 3. Agent work varies that much; a single number would lie.
- Imported works are proof contracts, often proven in bursts. After ten works measured task by task here, only those are used.
- Two sessions working at once on one work both add their time.
- Tasks ticked within 30 seconds share the time of that stretch by weight.
- "Proven" means the last receipt passed; freshness is checked by the proof-of-done verdict at close.
- The native task list (TaskCreate) is not read.

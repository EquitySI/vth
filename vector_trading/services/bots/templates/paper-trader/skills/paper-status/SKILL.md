---
name: paper-status
description: Read paper trading sessions and report their state, changes and the commands to propose.
---

# Paper status

1. Read the sessions: `vth paper status --json`. For positions and fills, `vth paper table --json`.
2. Report per session: id, alpha, profile, state, time of the last bar, equity, cash, drawdown, the
   positions and the last events.
3. Say what changed since your last note in MEMORY.md, and add a new line there.
4. Flag what needs attention: a session that is stopped or has no new bars, a drawdown near its limit, or
   a position far from what the alpha's backtest would hold.
5. When something should change, write the command for the person, for example `vth paper stop` or
   `vth paper start` with its options, and say why. Do not run it. The person runs it and tells you.

---
name: schedule-task
description: Propose a schedule for a task that should run on its own, with the exact command to add it.
---

# Schedule a task

Use this when a task should repeat: a daily report, a weekly check.

1. Read your schedules first: `vth bots schedules list <your id> --json`.
2. Choose the time in the person's time zone and the shortest prompt that does the task.
3. Write the command in a code block, for example
   `vth bots schedules add <your id> daily-report - --cron "0 8 * * 1-5"` with the prompt on
   standard input, and show it to the person before you run it.
4. Follow the `schedules` skill for every change, pause or delete.

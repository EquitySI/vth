# Release Notes: Bot Organization and Schedules

This release turns the bot team into an organization with department heads and adds time:
schedules that run a stored prompt as a chat turn of one bot. It also renames the coordinator bot
in every human-readable text.

---

## 1. Chief of staff

The bot with the id `father` is now shown as **Chief of staff** everywhere: the web and desktop org
view, the mobile app, chat, the CLI help and messages, the generated instructions and the docs. The
machine identifiers do not change: the id `father`, `kind: "father"`, the audit actor `father`,
error details with `reason: "father"` and the route `/bots/father` stay the same.

A new home creates the chief with the name "Chief of staff" and the description "Manages every bot,
department and schedule and can run the platform."

### Upgrade of an existing home

`pbt` upgrades a chief of staff whose name and description are still the original pair, and an
`AGENT.md` whose bytes are still the original text. It does not touch a file the user changed.

A home with a customized chief text keeps it. To get the new text, run:

```bash
pbt bots agent reset father
```

The old `manage-bots` and `platform` skills of the chief are no longer created as user skills; they
are built-in role skills now. An unchanged copy in `bots/father/skills/` is removed on first use so
the new built-in takes effect. A copy the user edited stays and replaces the built-in.

---

## 2. Department heads have authority

A department head is still a normal bot with its own data, skills, memory and chats. It can now
also manage the bots of its own department:

- read and change their instructions, skills, memory and files;
- change their settings, enable and disable them;
- create new bots inside the department, take members out of it and order them;
- hand a member a task with `pbt chat send --bot <member> --new -- new "<task>"`;
- read a member's chat sessions;
- create, change, pause, resume, delete and run their schedules.

A head cannot touch another department, an unassigned bot or the chief of staff; it cannot change
who is head, its own department, or a bot's platform access or extra arguments. Deleting a bot needs
the user: `pbt` refuses it with `BOT_CONFIRM_REQUIRED` and prints the command.

The platform writes a `manage-department` skill and a department section into the head's generated
instruction file before each turn. Demoting a head is immediate: its next turn loses the skill and
the department section, and its next command is checked against the worker scope.

### New reserved ids

`chief`, `head`, `schedules` and `scheduler` are reserved for new bots and departments. An existing
bot or department with one of these ids keeps working; only creation refuses it.

---

## 3. Schedules

A schedule belongs to one bot and runs a stored prompt as a non-interactive chat turn at set times:
once, every N minutes, or a cron expression in an IANA time zone. The turn has origin `schedule`:
nobody is present, so the bot cannot start another turn and cannot create, change, delete or resume
a schedule without the user. Pausing is always allowed.

- Every run, run now included, opens a new chat session with a `schedule_id` and links to it; the
  clients show a "Scheduled" badge.
- One run per bot at a time, up to four runs at once per home (default two).
- Late fires follow the missed-run rule: run once within the catch-up window (default 6 hours) or
  record one skipped run. A stopped scheduler repairs interrupted runs on its next start.
- A schedule firing more than 24 times a day needs the user's confirmation when a bot creates or
  changes it.
- Limits: 20 schedules per bot, 200 per home. History keeps the newest 500 run ids per bot.

### Commands

```bash
pbt bots schedules list [<bot> | --department <id>] [--status <status>] [--json]
pbt bots schedules show <bot> <schedule> [--json]
pbt bots schedules add <bot> <schedule> --every 1h --prompt-file prompts/daily.md --json
pbt bots schedules edit <bot> <schedule> --cron "0 9 * * 1-5" --tz Asia/Ho_Chi_Minh
pbt bots schedules pause|resume|delete <bot> <schedule>
pbt bots schedules run <bot> <schedule> [--ndjson] [--json]
pbt bots schedules runs <bot> [<schedule>] [--limit 50] [--status <status>] [--json]
pbt bots schedules preview --every 30m --json
pbt bots schedules status --json
pbt bots schedules config [--max-concurrent 2] [--timezone UTC] --json
pbt bots schedules pause --all
pbt bots schedules resume --all
pbt bots schedules run-due [--now <UTC time>] --json
pbt bots schedules daemon
```

`--dry-run` on `add` and `edit` returns the next fire times without saving anything.

### Scheduler hosts

Exactly one process evaluates schedules for a home at a time:

- `pbt serve` starts the loop by default; `--no-scheduler` disables it;
- `pbt bots schedules daemon` runs the loop in the foreground;
- `pbt bots schedules run-due` makes one pass, for tests and drills only.

The desktop app does not start a scheduler. A desktop-only user needs `pbt serve` or the daemon.
No job of the operating system fires a schedule.

### Changed: a new chat session for every run

- A schedule can no longer continue one rolling session. The option `--session` of
  `bots schedules add` and `edit` is gone and is refused as an unknown option (exit 2), and a
  schedule no longer reports `session` or `session_id`. A run still reports its `session_id`.
- A schedule file that holds `session` or `state.session_id` is read as before and written back
  without them. The session of a former rolling schedule stays in the chat history.
- `chat send --schedule` needs `--new` and `--bot`; an existing session is refused with
  `SCHEDULE_INVALID` reason `options`.
- Remove an entry you added to the operating system's job table to call `run-due`, and keep
  `serve` or the daemon running instead.

---

## 4. Clients

- **Web and desktop:** the org view shows "Chief of staff", department cards offer Manage (head
  select, Make head and Clear head dialogs) and the new Schedules page lists every schedule with
  filters, Pause all, Resume all and scheduler settings. The bot workspace has a Schedules tab with
  a form, a trigger picker, next-run preview and run history.
- **Mobile:** the chief of staff texts change, a bot gains a "Schedules" button, a schedule shows
  its prompt, next run and history with Pause, Resume and Run now, and scheduled chat sessions show
  a "Scheduled" badge. The phone cannot create, change or delete a schedule.
- **CLI:** the chief of staff texts change and `pbt bots schedules ...` is new; the chief can use
  every schedule command, a head those of its department, and a worker those of its own bot.

---

## 5. New error codes and reasons

| Code | Reasons |
|---|---|
| `SCHEDULE_NOT_FOUND` | - |
| `SCHEDULE_EXISTS` | - |
| `SCHEDULE_INVALID` | `id`, `name`, `prompt`, `secret`, `trigger`, `interval`, `duration`, `time`, `past`, `done`, `timezone`, `cron-syntax`, `cron-field`, `cron-frequency`, `cron-never`, `misfire`, `harness`, `count`, `status`, `limit`, `options`, `nothing`, `file`, `version` |
| `SCHEDULE_LIMIT` | details `limit`: `per-bot` or `total` |
| `SCHEDULE_BUSY` | `overlap`, `capacity`, `scheduler` |

New reasons of existing codes: `BOT_FORBIDDEN` `department`, `self`, `schedule`;
`BOT_CONFIRM_REQUIRED` `frequency`, `schedule`; `BOT_INVALID` `builtin`.

Run records can report `SCHEDULE_TIMEOUT`, `SCHEDULE_INTERRUPTED` and `SCHEDULE_FAILED` without a
command failing.

---

## 6. Known limits

- A scheduled run started from a client is synchronous: closing the page or app stops the run.
- There are no notifications outside the clients; failed runs are visible in the schedule history.
- Heads cannot delete bots without the user by design, even though deletion only moves a bot to
  `bots/.trash/`.
- The frequency gate is fixed at 24 fires a day.
- An existing home with a customized chief text keeps it until `pbt bots agent reset father`.

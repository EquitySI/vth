# Bot Organization and Schedules

Bot mode gives Vector Trading Harness a persistent team of named agents ("bots"). Each bot has its
own workspace under `<home>/bots/<id>/`, its own instructions, skills, memory and files, and chats
with an agent CLI. Bots are organized into departments; each department may have a head with
authority over its own members. The bot with the id `father` is the **chief of staff** and manages
every bot, department and schedule.

Every human-readable surface calls that bot "Chief of staff"; the id `father`, the kind `father`,
the audit actor `father` and the route `/bots/father` never change.

---

## 1. Roles

| Role | Who | What it may do |
|---|---|---|
| Chief of staff | The bot `father` (always exists) | Every bot, department and schedule; most platform commands; hands tasks to any bot. |
| Head | The bot named as a department's `head` in `departments.json` | Its own bot and the bots of its own department: their instructions, skills, memory, files, settings and schedules. It cannot touch another department, an unassigned bot or the chief of staff. |
| Worker | Every other bot | Its own bot, its own schedules and, with `platform_access: read`, read-only platform commands. |

A head may create a bot inside its department, enable or disable a member, take a member out of
the department, hand a member a task and manage its schedules. Deleting a bot always needs the
person: `vth` refuses it with `BOT_CONFIRM_REQUIRED` and prints the command for the user to run.

Authority is computed from `departments.json` each time a command is enforced, so demoting a head
(clearing the department head) takes effect on its next turn and its next command.

### Built-in skills

Before every turn the platform regenerates role skills into `<bot>/.vt/skills/`:

| Role | Skills |
|---|---|
| Chief of staff | `manage-bots`, `platform`, `schedules` |
| Head | `manage-department`, `schedules` |
| Worker | `schedules` |

A user skill with the same name in `skills/` replaces the built-in for that bot. The instruction
file (for example `CLAUDE.md`) is regenerated before each turn and lists the department of a head.

---

## 2. Workspace layout

| Area | Path | Purpose |
|---|---|---|
| Instructions | `AGENT.md` | Persona and operational rules (Markdown, up to 64 KiB). |
| Configuration | `bot.json` | Bot metadata, harness options and platform access. |
| Skills | `skills/<skill>/SKILL.md` | User skills with YAML frontmatter. Up to 50 per bot. |
| Built-in skills | `.vt/skills/<skill>/SKILL.md` | Platform-owned role skills, regenerated before each turn. |
| Memory | `memory/` | Notes and files (up to 100 files, 1 MiB). `MEMORY.md` is the index. |
| Files | `files/` | Working files and reports (up to 200 MiB). |

Schedules and their history live outside the bot directory, in `<home>/bots/.schedules/`:

```text
.schedules/
  settings.json          scheduler settings (kill switch, concurrency, default time zone)
  scheduler.json         heartbeat of the running scheduler
  bots/<bot_id>.json     the schedules of one bot
  runs/<bot_id>.jsonl    one JSON line per run
  locks/                 scheduler, per-bot and concurrency locks
```

---

## 3. Authority and guard rails

When a harness runs for a bot, `VT_BOT_ID` is set. Every `vth` process checks it before running:

- **Chief of staff scope:** the chief manages every bot, department and schedule. Commands that
  need the user's confirmation (`paper start`, data downloads, deletions) are refused with
  `BOT_CONFIRM_REQUIRED` and the exact command is printed for the user.
- **Head scope:** bound to the head's id and department. A command that names a bot outside the
  department is refused with `BOT_FORBIDDEN` reason `department`; a command that needs the head
  itself where a member is required is refused with reason `self`.
- **Worker scope:** only the caller's own bot. A command that names another bot is refused with
  `BOT_FORBIDDEN` reason `bound`.

Options are parsed strictly: long options only, with the value as a separate word, and positionals
after `--` when a value could be mistaken for an option.

### Trading a demo account

Every bot with `platform_access: read` (a worker, a head and the chief of staff) trades a **demo
account** by itself, in a chat at the PC and in a scheduled turn. Nobody is asked. `vth` proves from
the stored account that it is one (`binance-demo`, `binance-sandbox` or `dnse-sandbox`, each on its own
demo host) before the command runs, and again before each order leaves.

| On a demo account a bot may | Command |
|---|---|
| send, cancel and stop | `connectors submit`, `connectors cancel`, `connectors halt`, `live run`, `exec run` |
| read what became of it | `connectors orders`, `connectors fills`, `connectors account` (cash and positions), `connectors log` |

- The line must name the account as `<connector>:<account>`, once:
  `vth connectors orders binance-demo:main`.
- `--help` on the five order commands works for every one of these bots, with or without an account.
- For any other account nothing changes: a worker and a head are refused with `BOT_FORBIDDEN`, and a
  live account is never traded by a bot.
- A bot can halt an account and cannot resume it. The caps of the account and Halt hold for a bot as
  for a person.
- `connectors positions` reads every account at once, so only the chief of staff runs it.
- While a demo account with a cap is stored, the instructions of each of these bots say all this in a
  few lines. They name no account: tell the bot which one to use, in the chat or in the prompt of the
  schedule.
- A scheduled turn whose order was refused or failed ends `failed` and raises one alert. Reading the
  help does neither.
- While you chat from a phone, a bot does none of this.

What a bot reads becomes part of its turn, so it reaches the model service of its harness.

### Origin

`VT_BOT_ORIGIN` records where a turn came from:

| Origin | Meaning |
|---|---|
| `local` | A person on the computer, or a chain of delegated turns that began locally. |
| `remote` | The phone through `vth serve --remote`. |
| `schedule` | A scheduled run. Nobody is present. |

A scheduled turn cannot start another turn: `chat send` and `bots schedules run` are refused with
`BOT_FORBIDDEN` reason `schedule`. Creating, changing, deleting or resuming a schedule in that turn
needs the user (`BOT_CONFIRM_REQUIRED` reason `schedule`); pausing is always allowed. Delegated
`chat send` turns pass the origin of the turn that started them on to the harness they start.

### What is not enforceable, said plainly

A harness is an agent CLI running as the user, with the user's files, network and shell. The
platform starts it in the bot directory and sets `VT_BOT_ID`, but it cannot stop the harness from:

- reading or writing any file the user can, including other bots' directories, `chat.sqlite3`,
  `harnesses.json` and alpha files;
- running any program, including `vth` with `VT_BOT_ID` unset or set to `father`;
- calling the local gateway (`vth serve` on `127.0.0.1` has no login) with any argv;
- reading instruction files in parent directories of the bot directory.

The scopes are guard rails: they stop mistakes and prompt-injected content from reaching the
platform through `vth`, and they record attempts in the audit log. They are not a security boundary
between bots. Bots that must not see each other's data need separate homes or operating-system
users.

Place the Vector Trading Harness home outside any repository checkout so that harnesses do not
discover parent instruction files.

---

## 4. Schedules

A schedule stores a prompt and a trigger, and runs the prompt as a non-interactive chat turn of one
bot. The prompt is copied into the schedule when it is created; later changes to a prompt file do
not change it.

### Triggers

| Trigger | Example | Meaning |
|---|---|---|
| Once | `--at "2026-12-01 09:00" --tz Asia/Ho_Chi_Minh` | One instant. |
| Interval | `--every 30m` | Every N minutes (5 minutes to 30 days), anchored at the minute it was set. |
| Cron | `--cron "0 9 * * 1-5" --tz Asia/Ho_Chi_Minh` | Five fields: minute, hour, day of month, month, day of week. |

Cron supports `*`, `N`, `A-B`, `*/S` and `A-B/S`; no names, no seconds and no macros. Consecutive
fire times must be at least five minutes apart. When both day of month and day of week are
restricted, a day matches when either matches. Time zones are IANA names (for example
`Asia/Ho_Chi_Minh`, `America/New_York`, `UTC`). A missing local time in a spring-forward gap fires
at the shifted time; an ambiguous time in a fall-back gap fires once, at the earlier instant.

### Run behavior

- A run is one `chat send` turn with `VT_BOT_ORIGIN=schedule`. Every run, run now included, opens a
  new chat session. The session carries the `schedule_id`, and the run record carries the session id,
  so a run links to its own chat.
- A schedule file written by an earlier version may still hold a session setting and a stored session
  id. Both are ignored when the file is read and left out at the next write; the old chat session
  stays in the history.
- One run per bot at a time. A second fire while the bot is running is recorded as `skipped`
  reason `overlap`. The home runs at most `max_concurrent_runs` turns at once (1 to 4, default 2);
  a fire with no free slot waits for the next pass.
- A machine that was off or asleep makes a fire time late. Within 5 minutes the run starts. Later,
  `--misfire run-once` (default) starts one run when the computer is back within the catch-up window
  (default 6 hours), and `--misfire skip` records one `skipped` reason `missed`.
- A run has a timeout (default 30 minutes, `--timeout 30m`). A stopped scheduler marks an
  interrupted run `failed` with `SCHEDULE_INTERRUPTED` on the next start.
- A turn that could not start because other `vth` processes kept the bots busy (`BOT_BUSY`) is tried up
  to 2 more times within the same run, a few seconds apart. A turn that began is never started again.
  A try that did not start leaves no chat session.
- A scheduled turn that could not start ends `failed` and raises one alert.
- A run of a registered command that ends `failed` or `timeout`, or in which an order was refused or failed,
  raises one alert, also when the command itself ended well. A cancelled or skipped run raises none. A sign-in
  that waits for a code has its own alert.
- A run that was cut off, because `vth serve` or the PC stopped, raises one alert when `vth serve` starts
  again. vth does not run it again: look at what it did before you run it yourself.
- Statuses: `active`, `paused`, `done` (a one-time schedule that fired), `bot-disabled` and
  `scheduler-paused` (the home's kill switch is on). Run statuses: `running`, `ok`, `failed`,
  `timeout`, `skipped`.
- Limits: 20 schedules per bot and 200 per home. A bot that creates or changes a schedule firing
  more than 24 times a day needs the user's confirmation (`BOT_CONFIRM_REQUIRED` reason
  `frequency`).
- Run history keeps the newest 500 run ids per bot. The reply itself lives in the chat session.

### Managing schedules

```bash
# List, inspect
vth bots schedules list [<bot> | --department <id>] [--status <status>] [--json]
vth bots schedules show <bot> <schedule> [--json]

# Add: the prompt comes from standard input ('-') or from a file below the bot's files/
vth bots files write analyst prompts/daily.md - < prompt.md
vth bots schedules add analyst daily --name "Daily report" --cron "0 9 * * 1-5" \
  --tz Asia/Ho_Chi_Minh --prompt-file prompts/daily.md --json

# Dry run: show the next fire times without saving
vth bots schedules add analyst daily --every 1h --prompt-file prompts/daily.md --dry-run --json
vth bots schedules preview --cron "0 9 * * 1-5" --tz Asia/Ho_Chi_Minh --json

# Change, pause, resume, delete
vth bots schedules edit analyst daily --every 2h
vth bots schedules pause analyst daily
vth bots schedules resume analyst daily
vth bots schedules delete analyst daily

# Run once now and read the history
vth bots schedules run analyst daily --json
vth bots schedules runs analyst daily --json

# The whole home: scheduler state and settings
vth bots schedules status --json
vth bots schedules config --json
vth bots schedules config --max-concurrent 3 --timezone Asia/Ho_Chi_Minh
vth bots schedules pause --all
vth bots schedules resume --all
```

`bots schedules run` works for a paused schedule, a finished one-time schedule and while the kill
switch is on; it does not change the next fire time. A disabled bot is refused with
`BOT_FORBIDDEN` reason `disabled`.

The chief of staff manages every schedule. A head manages the schedules of its own department;
a worker manages its own. The web app, the desktop app and the CLI act as the user and see every
schedule. The phone can list, show, watch, pause, resume and run schedules, but cannot create,
change or delete them.

---

## 5. Scheduler hosts

Exactly one process at a time evaluates schedules for a home; a lock file guarantees it. Three
hosts are available:

| Host | Command | Use |
|---|---|---|
| The web server | `vth serve` (default) | The usual choice. It also serves the API and web UI. `--no-scheduler` disables the loop. |
| A foreground loop | `vth bots schedules daemon` | A terminal runs it until Ctrl-C or SIGTERM. |
| One pass | `vth bots schedules run-due` | Tests and drills only. |

The loop ticks every 30 seconds. A second scheduler for the same home reports
`SCHEDULE_BUSY` reason `scheduler` and does not start. The desktop app never starts a scheduler by
itself: a desktop-only user needs `vth serve` or the daemon. The operating system's job tables play no
part: schedules fire only while one of those two processes runs.

### One pass, for tests and drills

`vth bots schedules run-due` makes one pass and returns. It exits 0 for `done`, `busy`, `paused` and
`idle` and prints what it started and skipped. If `vth serve` or the daemon already holds the lock,
the pass reports `busy` and changes nothing. A pass takes the current time;
`--now "2026-11-23T02:00:10Z"` evaluates as if that instant were now, and the schedules' state moves
as if that time had come.

---

## 6. CLI reference

### Bots

```bash
vth bots list [--department <id> | --unassigned] [--json]
vth bots show <id> [--json]
vth bots create <id> --name "Analyst" --department research --harness claude
vth bots edit <id> --name "Senior Analyst" --model opus
vth bots enable|disable <id>
vth bots move <id> --department ops [--position 0]
vth bots move <id> --unassigned
vth bots delete <id> [--purge]
```

The harness of a bot is a plugin: `vth plugins install equitysi/claude-code` for `claude`. While it is not
installed, a chat with the bot says so and its schedules fail with the same sentence and one alert; no other
harness takes over. `vth doctor` names it, and `vth plugins install --missing` installs it. A bot without a
harness of its own uses the chat default (`vth chat harnesses` shows which one that is).

### Instructions, skills, memory and files

```bash
vth bots agent show <id>
vth bots agent set <id> - < instructions.md
vth bots agent reset <id>
vth bots skills list|show|delete <id> [<skill>]
vth bots skills set <id> <skill> - < SKILL.md
vth bots memory list|show|delete <id> [<file>]
vth bots memory append <id> -- "Observed trend change in VN30F"
vth bots memory set <id> <file> - < notes.md
vth bots files list <id> [--path subfolder]
vth bots files read <id> <path> [--base64]
vth bots files write <id> <path> - < data.csv
vth bots files delete <id> <path> [--recursive]
```

`bots skills list` includes the role's built-in skills with `builtin: true`. Writing a skill with a
built-in name replaces the built-in for that bot; deleting a name that is only built in is refused
with `BOT_INVALID` reason `builtin`.

### Departments

```bash
vth departments list [--json]
vth departments show <id> [--json]
vth departments create <id> --name "Research" --description "Strategy research"
vth departments edit <id> --head analyst
vth departments edit <id> --clear-head
vth departments delete <id> [--move-to <other_dept> | --force]
```

### Chat

```bash
vth chat send --bot analyst --new -- new "Analyze the latest momentum run"
vth chat send <session_id> "What was the Sharpe ratio?"
vth chat sessions list --bot analyst
vth chat sessions show <session_id>
```

A session started by a schedule shows its `schedule_id` in `chat sessions list --json` and a
"Scheduled" badge in the web and mobile chat lists.

### Audit

Every mutation, guarded command, refusal and scheduled run is recorded in
`<home>/bots/audit.log` as JSON lines. Run lines use kind `run`, actor `scheduler` and origin
`schedule`.

```bash
vth bots audit [--limit 50] [--actor <actor>] [--target <id>] [--json]
```

---

## 7. Web, desktop and mobile

- **Org view (`/bots`):** the chief of staff card, department cards with their heads, and unassigned
  bots. Department dialogs create and order departments and choose or clear a head; "Manage" opens
  the department drawer with a head select and links to the head's chat and the department's
  schedules.
- **Bot workspace (`/bots/<id>`):** Chat, Instructions, Skills, Memory, Files, **Schedules** and
  Settings. The Schedules tab lists the bot's schedules, opens a detail pane with the prompt, next
  runs and run history, and can run now, pause, resume, edit and delete.
- **Schedules page (`/bots/schedules`):** every schedule in the home, filtered by department, bot
  and status, with "Pause all", "Resume all" and scheduler settings. A banner appears when all
  schedules are paused or no scheduler is running.
- **Mobile:** a "Schedules" button on a bot lists its schedules; a schedule opens its prompt, next
  run, run history and Pause/Resume/Run now. A scheduled chat session carries a "Scheduled" badge.
  The phone cannot create, change or delete schedules.

---

## 8. Error codes

| Code | When |
|---|---|
| `BOT_FORBIDDEN` | A command outside the caller's scope (`bound`, `department`, `self`, `schedule`, `session`, `disabled`). |
| `BOT_CONFIRM_REQUIRED` | The user must run the command (`confirm`, `remote`, `schedule`, `frequency`). |
| `SCHEDULE_NOT_FOUND` | No such schedule for that bot. |
| `SCHEDULE_EXISTS` | The schedule id is already used by that bot. |
| `SCHEDULE_INVALID` | An invalid id, prompt, trigger, time zone, cron expression, time, option set, file or schema version. |
| `SCHEDULE_LIMIT` | 20 schedules per bot or 200 per home. |
| `SCHEDULE_BUSY` | Another run holds the bot (`overlap`), every concurrency slot is taken (`capacity`), or another scheduler runs for the home (`scheduler`). |
| `BOT_INVALID` | Invalid configuration or a built-in skill name that has no user skill. |

Run records can also report `SCHEDULE_TIMEOUT`, `SCHEDULE_INTERRUPTED` and `SCHEDULE_FAILED`.

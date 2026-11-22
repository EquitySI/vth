# Bot Mode

Bot Mode gives VectorTrading a persistent team of named AI agents ("bots") working in dedicated workspaces under `<home>/bots/<id>/`. Each bot has its own instructions (`AGENT.md`), skills, memory notes, and workspace files, and can be organized into departments managed by a special coordinator bot called the **Father**.

---

## 1. Concepts

### The Father
The Father is the coordinator bot created automatically on first use.
- **Role:** Manages all other bots and departments, plans assignments, and can execute platform commands.
- **Protection:** The Father cannot be deleted, disabled, moved into a department, or assigned arbitrary extra arguments.
- **Confirmation Gate:** Dangerous or irreversible operations (such as `paper start`, downloads, or data deletions) require explicit user confirmation. When the Father attempts these commands, `pbt` returns `BOT_CONFIRM_REQUIRED` and displays the exact command for the user to approve and run.

### Bots
Each bot is a named agent assigned to a role (e.g., `analyst`, `scout`, `risk-officer`).
- **Identity:** A 2-to-32 character lowercase identifier (letters, digits, single hyphens).
- **Harness:** Driven by any configured agent CLI (`claude`, `codex`, `agy`, `omp`, `opencode`, `grok`, `qwen` or `devin`; see `pbt chat harnesses`).
- **Platform Access:** Bots can have `"read"` access (allowing read-only platform commands like `runs list`, `alphas show`, `data preview`) or `"none"` access (strictly limited to their own workspace).

### Departments
Departments organize bots into an organizational structure (e.g., `research`, `operations`, `risk`).
- Each department has an ID, name, description, and list of members.
- A department can designate one member as its **head**.
- A bot belongs to at most one department at a time, or remains unassigned.

---

## 2. Bot Workspace Layout

Every bot works within its confined directory under `<home>/bots/<id>/`:

| Area | Path | Purpose |
|---|---|---|
| Instructions | `AGENT.md` | Persona and operational rules (Markdown, up to 64 KiB). |
| Configuration | `bot.json` | Bot metadata, harness options, and platform access settings. |
| Skills | `skills/<skill>/SKILL.md` | Reusable skills with YAML frontmatter (`name`, `description`). Up to 50 skills per bot. |
| Memory | `memory/` | Structured memory files (up to 100 files, 1 MiB total). `MEMORY.md` serves as the primary log. |
| Files | `files/` | Working files, datasets, and generated reports (up to 200 MiB total). |

When chatting with a bot (`pbt chat send --bot <id> ...`), VectorTrading generates a unified instruction file for the driver (e.g. `CLAUDE.md`, `AGENTS.md`) combining `AGENT.md`, the skill directory, and recent memory entries.

---

## 3. Isolation Model & Security

### Path Confinement
All file operations performed via `pbt bots ...` strictly enforce path confinement within the bot's directory:
- Path traversal (`..`), absolute paths, hidden files/directories, and backslashes are rejected (`BOT_FORBIDDEN`).
- Symlinks, Windows junctions, and hard links on read are refused.
- Atomic writes with process-safe locking ensure data integrity without partial writes.

### Scopes and Guard Rails
When an agent harness runs for a bot, `VT_BOT_ID` is set in the environment:
- **Bot Scope:** The bot's `pbt` commands can only inspect or modify its *own* workspace directory. Any command targeting another bot is rejected with `BOT_FORBIDDEN` reason `bound`.
- **Father Scope:** The Father can manage bots and departments and query platform data, but cannot run internal services or destructive commands without confirmation.
- **Mobile Scope:** Remote devices connected via `pbt serve --remote` have read-only access to bots, departments, and memory, and can chat with bots, but cannot create, modify, or delete bots.

### What is not enforceable, said plainly

A harness is an agent CLI running **as the user**, with the user's files, network and shell. The platform starts it in the bot directory and sets `VT_BOT_ID`, but it cannot stop the harness from:

- reading or writing any file the user can, including other bots' directories, `chat.sqlite3`, `harnesses.json` and alpha files;
- running any program, including `pbt` with `VT_BOT_ID` unset or set to `father`;
- calling the local gateway (`pbt serve` on `127.0.0.1` has no login) with any argv;
- reading instruction files in parent directories of the bot directory (for example Claude Code reads `CLAUDE.md` files of the parent directories; a home inside a repository leaks that repository's instructions into every bot).

So the bot and Father scopes are **guard rails**: they stop mistakes and instructions injected through content from reaching the platform through `pbt`, and they make every attempt visible in the audit log. They are not a security boundary between bots. Bots that must not see each other's data need separate homes or separate operating-system users.

> **Advisory:** Always place your VectorTrading home directory (`VT_HOME`, default `~/.vector-trading`) outside of any git repository checkout. This prevents agent tools from discovering and reading parent instruction files (such as repo-level `CLAUDE.md` or `AGENTS.md`).

---

## 4. CLI Reference

### Managing Bots
```bash
# List all bots (Father, by department, and unassigned)
pbt bots list [--department <id> | --unassigned] [--json]

# Show details of a bot
pbt bots show <id> [--json]

# Create a new bot
pbt bots create <id> --name "Analyst" --department research --harness claude --model sonnet

# Edit bot configuration
pbt bots edit <id> --name "Senior Analyst" --model opus

# Enable or disable a bot
pbt bots enable <id>
pbt bots disable <id>

# Move a bot to a department or unassign it
pbt bots move <id> --department ops [--position 0]
pbt bots move <id> --unassigned

# Delete a bot (moves to bots/.trash; use --purge to permanently delete)
pbt bots delete <id> [--purge]
```

### Instructions, Skills, Memory, Files
```bash
# View or update instructions (reads from stdin)
pbt bots agent show <id>
pbt bots agent set <id> - < instructions.md
pbt bots agent reset <id>

# Skills
pbt bots skills list <id>
pbt bots skills show <id> <skill>
pbt bots skills set <id> <skill> - < SKILL.md
pbt bots skills delete <id> <skill>

# Memory
pbt bots memory list <id>
pbt bots memory show <id> [file]
pbt bots memory append <id> "Observed trend change in VN30F"
pbt bots memory set <id> <file> - < notes.md
pbt bots memory delete <id> <file>

# Files
pbt bots files list <id> [--path subfolder]
pbt bots files read <id> <path> [--base64]
pbt bots files write <id> <path> - < data.csv
pbt bots files delete <id> <path> [--recursive]
```

### Departments
```bash
pbt departments list [--json]
pbt departments show <id> [--json]
pbt departments create <id> --name "Research" --description "Strategy research"
pbt departments edit <id> --head analyst --name "Quantitative Research"
pbt departments delete <id> [--move-to <other_dept> | --force]
```

### Chatting with Bots
```bash
# Start a new chat session with a bot
pbt chat send --bot analyst --new -- new "Analyze the latest momentum run"

# Continue an existing session
pbt chat send <session_id> "What was the Sharpe ratio?"

# List sessions filtered by bot
pbt chat sessions list --bot analyst
```

### Audit Log
Every mutation, bot command execution, and guarded refusal is recorded in `<home>/bots/audit.log` (JSON-lines format):
```bash
pbt bots audit [--limit 50] [--actor <actor>] [--target <id>] [--json]
```

---

## 5. Web, Desktop, and Mobile UI

- **Web UI (`/bots`):** Visual organizational chart displaying the Father, department cards, and unassigned bots. Menu actions to move bots, designate department heads, create departments and bots, or delete bots.
- **Bot Workspace (`/bots/<id>`):** Tabbed interface providing direct access to Chat, Instructions editor with conflict detection, Skills manager, Memory note logger and file editor, Files browser with upload/download, and Settings.
- **Mobile Remote:** The mobile companion app includes a dedicated **Bots** tab showing the org chart, bot profiles, memory lists, and chat interface for communicating with bots on your workstation while away from your desk.

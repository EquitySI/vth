# Release Notes: Bot Mode

VectorTrading introduces **Bot Mode**, adding persistent, autonomous AI agent personas that work together in structured workspaces. Each bot operates under clear guard rails, maintains persistent memory and reusable skills, and can be organized into departments overseen by a root coordinator agent—**the Father**.

---

## 1. What's New

### The Father Bot
- **Root Coordinator:** Created automatically on first run in `bots/father/`.
- **Administrative Capabilities:** Coordinates bot assignments, creates and arranges departments, and delegates tasks to specialized bots.
- **Confirmation Safeguards:** Critical operations (e.g., `paper start`, live trading, data downloads, or deletions) require human confirmation. If the Father attempts these commands, `pbt` returns `BOT_CONFIRM_REQUIRED` and displays the exact command string for the user to execute.
- **Immutability:** The Father cannot be deleted, disabled, placed into a department, or configured with untrusted extra arguments.

### Bot Workspaces
- **Isolated Folders:** Each bot resides in its own directory `<home>/bots/<id>/` with distinct subdirectories:
  - `AGENT.md`: The bot's persona and instructions (up to 64 KiB).
  - `skills/`: Reusable skill definitions (`skills/<name>/SKILL.md`) with parsed frontmatter metadata.
  - `memory/`: Rolling memory notes and files, anchored by `memory/MEMORY.md`.
  - `files/`: Workspace scratchpad and reports directory.
- **Dynamic Instruction Generation:** When chatting with a bot (`pbt chat send --bot <id> ...`), VectorTrading materializes a driver-specific instruction file (e.g., `CLAUDE.md`, `AGENTS.md`) combining `AGENT.md`, registered skills, and recent memory notes.

### Departments and Org Structure
- **Hierarchical Grouping:** Organize bots into departments (`pbt departments ...`) with custom ordering and designated department heads.
- **Display Order:** Ordered org chart keeping the Father first, departments in sequence, and unassigned bots grouped at the end.

### User Interfaces
- **Web UI & Desktop App:**
  - Dedicated `/bots` page with interactive organizational cards, drag-and-drop or menu-based bot movement, department creation, and head assignment.
  - Full-featured Bot Workspace (`/bots/<id>`) containing tabs for Chat, Instructions (with optimistic concurrency and conflict detection), Skills, Memory, Files, Settings, and Activity audit log.
- **Mobile Remote App:**
  - Dedicated **Bots** tab showing the org chart, bot profiles, and memory logs.
  - Direct chat with bots on your PC through the mobile client.

### CLI Suite
- `pbt bots ...`: Full management commands (`list`, `show`, `create`, `edit`, `enable`, `disable`, `delete`, `move`).
- `pbt bots agent ...`: Inspect, set, and reset bot instructions.
- `pbt bots skills ...`: Inspect, add, edit, and delete bot skills.
- `pbt bots memory ...`: List memory files, append notes, and manage memory documents.
- `pbt bots files ...`: Confined file management within the bot workspace.
- `pbt bots audit`: Query the JSON-lines audit trail (`<home>/bots/audit.log`).
- `pbt departments ...`: Create, edit, list, and delete departments.
- `pbt chat send --bot <id>`: Target conversations to specific bots.

---

## 2. New Error Codes

| Error Code | Meaning |
|---|---|
| `BOT_NOT_FOUND` | Named bot does not exist. |
| `BOT_EXISTS` | A bot with this ID already exists. |
| `BOT_DISABLED` | The bot is currently disabled and cannot receive messages. |
| `BOT_INVALID` | Bot configuration, frontmatter, name, ID, or schema is invalid. |
| `BOT_CONFLICT` | An `--if-match` hash check failed (the file changed since it was opened). |
| `BOT_LIMIT` | Storage or count limit reached (e.g. 64 KiB per skill, 1 MiB memory, 200 MiB files). |
| `BOT_BUSY` | Lock timeout on `<home>/bots/.lock` while another process is modifying bot state. |
| `BOT_FORBIDDEN` | Path traversal attempt, symlink/hardlink violation, or unauthorized bot command. |
| `BOT_CONFIRM_REQUIRED` | Command requires human approval; the exact command line is returned for the user to run. |
| `DEPARTMENT_EXISTS` | A department with this ID already exists. |
| `DEPARTMENT_NOT_FOUND` | Named department does not exist. |
| `DEPARTMENT_NOT_EMPTY` | Cannot delete department containing members without `--force` or `--move-to`. |
| `DEPARTMENT_LIMIT` | Maximum limit of 50 departments reached. |

---

## 3. Limits of Isolation

The Bot Mode isolation model is designed around explicit **guard rails** and containment:

- **Enforced via `pbt`:** Path confinement prevents `..`, absolute paths, symlinks, and hard links. Scopes enforce that bot processes can only execute commands bound to their own bot ID, and all actions are recorded in `<home>/bots/audit.log`.
- **Operating System Boundary:** The agent CLI harness runs under the user's operating system account. The platform cannot prevent an agent from invoking shell commands directly or reading files accessible to the user outside of `pbt`. Scopes provide guard rails against accidents and prompt injection, not containerized security boundaries between bots.
- **Repository Isolation:** To prevent agent harnesses from reading parent-directory instruction files (such as repo-level `CLAUDE.md` or `AGENTS.md`), always place your VectorTrading home directory outside of any git repository (e.g. `~/.vector-trading`).

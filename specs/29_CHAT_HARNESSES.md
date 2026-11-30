# Spec 29: Chat Harnesses and Agent CLI Drivers

| | |
|---|---|
| **Status** | Ready. Living checklist: tick a box in the change that completes it. |
| **Milestone** | M3 (CLI & services), M4 (Web UI & Desktop), M5 (TUI) |
| **Decisions** | [D-74](24_DECISIONS_AND_OPEN_QUESTIONS.md) (chat with agent CLIs through `vth chat`), [D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the CLI is the one interface) |
| **Code** | `vector_trading/services/chat/`, `vector_trading/cli/commands/chat.py`, `web/src/pages/Chat.tsx`, `apps/tui/src/` |
| **Related** | [28 CLI as core interface](28_CLI_CORE_AND_CLIENTS.md), [13 CLI](13_CLI.md), [19 Coding rules](19_CODING_RULES.md) |

---

## 1. Goal and Overview

Vector Trading Harness enables researchers, developers, and autonomous trading strategies to interact
directly with coding agent CLIs installed on the user's workstation ("harnesses").
Interactions take place uniformly across the CLI (`vth chat`), the web UI, the desktop app,
and the terminal UI (TUI).

A **harness** is an autonomous agent CLI tool. Examples include Antigravity (`agy`), Claude Code
(`claude`), Codex (`codex`), oh-my-pi (`omp`, `pi`), and others.

The framework defines a clean driver abstraction:
- **Detection**: automatic discovery of installed CLIs on `PATH` and standard user directories.
- **Configuration**: per-harness configuration stored locally in `<home>/chat/harnesses.json`.
- **Model discovery**: querying supported models for a harness, or specifying a custom model id.
- **Session & message store**: local conversation history, metadata, and full-text search stored in `<home>/chat/chat.sqlite3`.
- **Streaming send**: execution of prompt turns non-interactively, streaming deltas via NDJSON, and recording conversation state.
- **Process management and cancellation**: graceful termination of process trees when cancelled via `CancelToken` or `VT_CANCEL_FILE`.

The first implemented driver is **Antigravity (`agy`)**. All other drivers follow the same driver contract.

---

## 2. Driver Inventory

| Harness | CLI Binary | Status | Notes |
|---|---|---|---|
| `agy` | `agy` | Implemented | Print mode (`agy -p "<text>" --model <m> [--conversation <id>] --output-format stream-json`) |
| `claude` | `claude` | Implemented | Print mode (`claude -p "<text>" [--model <m>] [--resume <id>] --verbose --output-format stream-json --include-partial-messages`) |
| `codex` | `codex` | Implemented | Exec mode (`codex exec --json --skip-git-repo-check [-m <model>] <prompt>`, resume with `codex exec resume <thread_id> <prompt>`) |
| `devin` | `devin` | Implemented | Print mode (`devin -p --respect-workspace-trust false [--model <m>] [-r <id>] [extra_args...] -- <prompt>`) |
| `glm` | None | No standalone CLI (via other harnesses) | Reached via supported harnesses (e.g. `claude`, `opencode`) configuring Z.ai provider/base URL |
| `grok` | `grok` | Implemented | Print mode (`grok -p --output-format streaming-json [-m <model>] [--reasoning-effort <effort>] [--resume <session_id>] [extra_args...] [--] <prompt>`) |
| `omp` | `omp` | Implemented | Print mode (`omp -p "<text>" --model <m> [--resume <id>] --mode json`) |
| `opencode` | `opencode` | Implemented | Run mode (`opencode run --format json [-m <model>] [--session <id>] [--] <prompt>`) |
| `qwen` | `qwen` | Implemented | Print mode (`qwen -p "<text>" [--model <m>] [--resume <id>] --output-format stream-json --include-partial-messages`) |
| `pi` | `pi` | Planned | Upstream project (CLI flags differ: `--session` vs `--resume`, text `--list-models`) |

---

### 2.1 Antigravity Protocol (`agy`)

Print mode invocation:
`agy -p "<text>" --model <m> [--effort <level>] [--conversation <id>] --output-format stream-json`

Event stream format:
- Init event: `{"event": "init", "conversation_id": "...", "init": {...}}`
- Step update: `{"event": "step_update", "step_update": {"text_delta": "...", "usage": {...}}}`
- Result event: `{"event": "result", "result": {"response": "...", "status": "SUCCESS", "usage": {...}}}`

Model and reasoning discovery:
- **Models**: `agy models` outputs `id<TAB>Display name` lines (live). Stored in the model cache. If the command fails or times out, falls back to the built-in static models with a explanatory note.
- **Reasoning**: `--effort <level>` supports `low`, `medium`, `high`, `xhigh`, `max` (`source: "static"` from CLI flag specification). If a model ID already encodes effort (e.g. `gemini-3.8-flash-high`) and no explicit reasoning is passed, `--effort` is omitted so the model ID's intrinsic effort is respected. When `--reasoning <level>` is specified, `--effort <level>` is passed.

---

### 2.2 oh-my-pi Protocol (`omp`)

Non-interactive print mode invocation:
`omp -p --mode json [--model <model>] [--thinking=<level>] [--resume <session_id>] [extra_args...] <prompt>`

The user's prompt text is passed unchanged as an argument element.

Event stream format (line-delimited JSON on stdout):
1. **Session header**:
   `{"type": "session", "version": 3, "id": "<session_uuid>", "timestamp": "...", "cwd": "..."}`
   The `id` field provides the harness session ID for subsequent `--resume <session_id>` turns.
2. **Text deltas**:
   `{"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "contentIndex": 1, "delta": "..."}}`
   Emits incremental tokens/chunks as `delta` events.
3. **Turn completion & usage**:
   `{"type": "turn_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "..."}], "usage": {"input": N, "output": M, "totalTokens": T}, "stopReason": "stop"}}`
   Optionally followed by `{"type": "agent_end", "messages": [...]}`.
4. **Model discovery**:
   `omp models --json` returns `{"models": [{"id": "...", "selector": "...", "name": "...", "kind": "chat", ...}]}` (live). If no models are returned (e.g. no API keys configured) or the command fails, falls back to built-in static models with `source: "static"`.
5. **Reasoning levels**:
   `--thinking=<value>` supports `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `auto` (`source: "static"`).
6. **Cancellation & Errors**:
   Process tree is terminated when cancelled (`VT_CANCEL_FILE` or `cancel_token`). Errors (non-zero exit code or `errorMessage`) report clear messages with stderr context.

---

### 2.3 OpenCode Protocol (`opencode`)

Non-interactive run mode invocation:
`opencode run --format json [-m <model>[#<variant>]] [--session <session_id>] [extra_args...] [--] <prompt>`

The user's prompt text is passed unchanged as the last argument element, preceded by `--` to prevent flags inside prompt text from being parsed as CLI options.

Event stream format (line-delimited JSON on stdout):
1. **Session & Step Initialization**:
   `{"type": "step_start", "timestamp": ..., "sessionID": "<session_id>", "part": {"id": "...", "sessionID": "<session_id>", "type": "step-start", ...}}`
   The `sessionID` field identifies the conversation session across turns, resumed with `--session <session_id>`.
2. **Text Generation & Streaming**:
   `{"type": "text", "timestamp": ..., "sessionID": "...", "part": {"id": "...", "type": "text", "text": "...", "time": {...}}}`
   Text content from `part.text` or `part.delta` is emitted incrementally as `{"event": "delta", "text": "..."}` chunks.
3. **Reasoning / Thinking**:
   `{"type": "reasoning", "part": {"type": "reasoning", "text": "..."}}`
   Emitted when `--thinking` is enabled. Internal chain-of-thought is skipped so user-facing text remains clean.
4. **Step Completion & Usage**:
   `{"type": "step_finish", "sessionID": "...", "part": {"type": "step-finish", "tokens": {"input": N, "output": M, "reasoning": R, "cache": {"read": CR, "write": CW}}, "cost": C}}`
   Extracts `input_tokens`, `output_tokens`, `reasoning_tokens`, cache usage, and dollar cost.
5. **Errors & Failures**:
   `{"type": "error", "timestamp": ..., "sessionID": "...", "error": {"type": "...", "message": "..."}}`
   Parsed into descriptive error messages on non-zero exit or error event.
6. **Model Discovery**:
   `opencode models` prints one `provider/model` identifier per line (live). Falls back to static list if the command fails.
7. **Reasoning Variants**:
   Variants are represented as `#<variant>` suffixes on the model identifier (`provider/model#variant`). Supported static levels are `low`, `medium`, `high` (`source: "static"`).
8. **Cancellation**:
   Process tree is terminated cleanly when cancelled (`VT_CANCEL_FILE` or `cancel_token`).

---

### 2.4 GLM Code / Z.ai Protocol & Investigation

An investigation was conducted (Issue #40) to determine whether an official standalone agent CLI exists for GLM Code / Z.ai.

#### Investigation Scope & Methodology
1. **npm Registry**:
   - Official scope `@z_ai`:
     - `@z_ai/coding-helper` (binaries `chelper`, `coding-helper`): Examined package metadata and scripts. Verified that this is a setup and configuration helper to connect multi-coding tools to the GLM Coding Plan; it is not an autonomous coding agent.
     - `@z_ai/zai-cli` (binary `zai-cli`): Examined package metadata and commands (`chat`, `image-gen`, `video-gen`, `task-query`, `audio-transcribe`, `web-search`, `web-read`, `doc-parse`). Verified that it is a general API utility client for Z.ai PaaS endpoints, not an interactive or autonomous coding agent CLI.
     - `@z_ai/mcp-server`: Model Context Protocol server exposing Z.ai API capabilities.
   - Searches for `glm-code`, `zcode`, `zcode-cli`: Unofficial community forks exist, but no official standalone agent CLI package is published by Z.ai.
2. **PyPI Registry**:
   - `zhipuai`: Official Python SDK for programmatic API access, not a coding agent CLI. No standalone coding agent CLI packages exist on PyPI.
3. **Official Documentation (`docs.z.ai`)**:
   - Reviewed "GLM Coding Plan" integration documentation (`docs.z.ai/devpack/` and `docs.z.ai/devpack/tool/others.md`).
   - The documentation explicitly lists supported coding tools: Claude Code, OpenCode, Codex, Pi, Cursor, Cline, Roo Code, etc., along with ZCode.
   - Integration guides for CLI agents (such as Claude Code and OpenCode) instruct users to configure environment variables pointing to Z.ai's endpoints (e.g. `ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic` or OpenAI-compatible endpoint `https://api.z.ai/api/coding/paas/v4`).
4. **Repository Analysis (`zai-org/ZCode`)**:
   - ZCode is an Agentic Development Environment (ADE) desktop application (Electron app with installers for macOS `.dmg`, Windows `.exe`, and Linux `.AppImage`).
   - Its internal CLI package (`apps/zcode-cli`) is private (`"private": true`), unreleased as an independent package, and designed as an internal component of the desktop workbench.

#### Outcome & Decision
- **No standalone agent CLI exists**: Z.ai does not provide an official standalone coding agent CLI equivalent to `agy`, `claude`, `codex`, `omp`, or `opencode`.
- **Harness routing**: GLM models (such as `glm-5.3`, `glm-5.3-flash`, `glm-5.2`) are reached in Vector Trading Harness by configuring already-supported agent harnesses:
  - Through **Claude Code (`claude`)**: set `ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic` and `ANTHROPIC_API_KEY=<key>`.
  - Through **OpenCode (`opencode`)**: configure Z.ai provider endpoints (`https://api.z.ai/api/coding/paas/v4`).
- Per the decision rule in the task brief, no dedicated `drivers/glm.py` wrapper is invented. The entry `glm` is recorded in the driver inventory as "No standalone CLI (via other harnesses)".

#### Verification Status
- **Verified**: Official documentation at `docs.z.ai` regarding supported tool integrations and endpoint URLs; npm package contents of `@z_ai/coding-helper` and `@z_ai/zai-cli`; architecture and distribution format of `zai-org/ZCode`.
- **Not verified**: Unofficial community wrappers or third-party forks, which are not official products of Z.ai / Zhipu.

---

### 2.5 Grok Build Protocol (`grok`)

Non-interactive print mode invocation:
`grok -p --output-format streaming-json [-m <model>] [--reasoning-effort <level>] [--resume <session_id>] [extra_args...] [--] <prompt>`

The user's prompt text is passed unchanged as an argument element, preceded by `--` to prevent flags inside prompt text from being parsed as CLI options.

Event stream format (newline-delimited JSON on stdout, `--output-format streaming-json`):
1. **Text Chunk Generation**:
   `{"type": "text", "data": "..."}`
   Emitted as `{"event": "delta", "text": "..."}` streaming chunks.
2. **Reasoning / Thought**:
   `{"type": "thought", "data": "..."}`
   Internal chain-of-thought tokens, skipped from user-facing response text.
3. **Tool Calls**:
   `{"type": "tool_call", "toolCallId": "...", "toolName": "...", "status": "in_progress", ...}` and `{"type": "tool_call_update", ...}`.
4. **Turn Boundary & Usage**:
   `{"type": "usage", "messageId": "...", "stopReason": "end_turn", "usage": {"input_tokens": N, "output_tokens": M, "cache_read_input_tokens": CR, "reasoning_tokens": R}}`.
5. **Completion & Session Identity**:
   `{"type": "end", "stopReason": "end_turn", "sessionId": "<session_id>", "requestId": "...", "usage": {...}, "total_cost_usd": C}`.
   The `sessionId` identifies the conversation session across turns, resumed with `--resume <session_id>`.
6. **Errors & Failures**:
   `{"type": "error", "message": "..."}`
   Emitted on failure (e.g. unauthenticated or model unavailable). Parsed into descriptive error messages on non-zero exit code or error event.
7. **Model Discovery**:
   `grok models` outputs available models formatted as `  * grok-4.6 (default)` and `  - grok-4.5` (live). Falls back to static list (`grok-4.6`, `grok-4.5`, `grok-build`) if the command fails.
8. **Reasoning Levels**:
   `--reasoning-effort <level>` (or `--effort <level>`) supports canonical levels: `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max` (`source: "static"`).
9. **Cancellation**:
   Process tree is terminated cleanly when cancelled (`VT_CANCEL_FILE` or `cancel_token`). All subprocess executions enforce `stdin=subprocess.DEVNULL`.

### 2.6 Qwen Code Protocol (`qwen`)

Non-interactive print mode invocation:
`qwen -p "<text>" [--model <model>] [--resume <session_id>] --output-format stream-json --include-partial-messages [extra_args...]`

The user's prompt text is passed unchanged as an argument element to `-p`.

Event stream format (line-delimited JSON on stdout):
1. **Streaming Text Deltas**:
   `{"type": "stream_event", "session_id": "<session_id>", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "..."}}}`
   Incremental text chunks are emitted as `{"event": "delta", "text": "..."}` events.
2. **Assistant Messages**:
   `{"type": "assistant", "session_id": "...", "message": {"id": "...", "role": "assistant", "content": [{"type": "text", "text": "..."}], "usage": {...}}}`
   Used as fallback response content if streaming deltas were not emitted.
3. **Session ID & Resume**:
   The `session_id` field is present in all event frames (`stream_event`, `assistant`, `result`), captured across turns and resumed with `--resume <session_id>`.
4. **Turn Completion & Usage**:
   `{"type": "result", "subtype": "success", "session_id": "...", "is_error": false, "result": "...", "usage": {"input_tokens": N, "output_tokens": M}}`
   Extracts `input_tokens` and `output_tokens` usage statistics and final response text.
5. **Errors & Failures**:
   `{"type": "result", "subtype": "error_during_execution", "session_id": "...", "is_error": true, "error": {"message": "..."}, "usage": {...}}`
   On non-zero exit code or `is_error: true`, extracts the error reason directly from `error.message`, `result`, or stderr.
6. **Model Discovery**:
   Live query via `qwen models` cached in `<home>/chat/models_cache.json`. If live enumeration fails or exits non-zero, falls back to built-in static models (`coder-model`, `qwen3.7-max`, `qwen3.8-max`, `qwen3.8-plus`, `qwen3.5-plus`) with `source: "static"` and an explanatory note.
7. **Reasoning Levels**:
   The Qwen Code CLI does not provide a reasoning/thinking effort flag. Returns an empty items list (`source: "static"`), hiding the reasoning picker in the UI. When explicit reasoning is passed, `--effort <level>` is forwarded.
8. **Cancellation**:
   Process tree is terminated cleanly when cancelled (`VT_CANCEL_FILE` or `cancel_token`).

### 2.7 Devin (Windsurf) Protocol (`devin`)

Non-interactive print mode invocation:
`devin -p --respect-workspace-trust false [--model <model>] [-r <session_id>] [extra_args...] -- <prompt>`

The user's prompt text is passed unchanged as an argument element preceded by `--` to prevent flags inside prompt text from being parsed as CLI options. Non-interactive print mode requires `--respect-workspace-trust false` so that the CLI does not fail or attempt an interactive workspace trust prompt. Child processes execute with a neutral working directory (the Devin user data directory `~/.local/share/devin` or system temporary directory) so that Devin does not scan, index, or modify workspace repository files.

Event stream format:
1. **Session Initialization & ID Capture**:
   - In JSON stream mode: emits an init event such as `{"type": "init", "session_id": "<session_id>"}`.
   - In plain-text print mode: captures session ID from header lines matching `Session ID: <id>` or from `devin list --format json`.
   - The session ID is recorded as `conversation_id` and resumed in subsequent turns via `-r <session_id>`.
2. **Text Deltas & Streaming**:
   - JSON stream deltas: `{"type": "delta", "delta": "..."}` or `{"type": "text", "text": "..."}`.
   - Text output chunks: lines emitted to stdout are streamed incrementally as `{"event": "delta", "text": "..."}` chunks.
3. **Turn Completion & Usage**:
   - `{"type": "result", "session_id": "...", "usage": {"input_tokens": N, "output_tokens": M, "total_tokens": T}}`.
   - When usage statistics are present, token counts are extracted and attached to the assistant message.
4. **Model Discovery**:
   - Live query: `devin models list --format json` returns model metadata including `model_uid`, `label`, and `description` (`source: "live"`).
   - Text fallback: `devin models list` outputs model identifiers organized by model family.
   - Offline / unauthenticated fallback: When not logged in or when the query fails, falls back to built-in static models (`claude-sonnet-4`, `claude-opus-4.6`, `opus`, `codex`) with `source: "static"` and an explanatory note (e.g. `"Devin CLI is not logged in (run 'devin auth login' to authenticate)"`).
5. **Reasoning / Thinking Levels**:
   - The Devin CLI does not expose an effort or thinking parameter. The driver returns an empty list (`items: []`, `source: "static"`), which causes the UI to hide the reasoning picker.
6. **Authentication & Error Handling**:
   - All subprocess calls use `stdin=subprocess.DEVNULL` and bounded timeouts.
   - If the CLI is not logged in, `devin auth status` or `devin models list` reports `"Not logged in. Run 'devin auth login' to authenticate."`
   - Non-interactive print mode detects the interactive login prompt or error message and immediately terminates without hanging, raising a descriptive `ConfigError`.
7. **Cancellation**:
   - The process tree is terminated gracefully when cancelled via `CancelToken`, `VT_CANCEL_FILE`, or `driver.cancel()`.

---

## 3. Configuration Contract

Per-harness configuration is persisted in JSON format at `<home>/chat/harnesses.json`. It is never checked into git.

### Schema

```json
{
  "harnesses": {
    "agy": {
      "path": "/home/user/.local/bin/agy",
      "enabled": true,
      "default_model": "gemini-3.8-flash-low",
      "extra_args": ["--dangerously-skip-permissions"]
    }
  }
}
```

### Configuration Rules
1. **Configured path precedence**: If `path` is specified in config and points to an executable file, it overrides auto-detection.
2. **Atomic writes**: Saving config writes to a temporary file in the same directory (`<home>/chat/harnesses.json.tmp.<pid>`) before atomic rename/replace.
3. **Invalid JSON handling**: Corrupted or unparseable JSON raises a descriptive `ConfigError` and never crashes the runtime.
4. **Driver arguments (`extra_args`)**: Extra CLI flags (such as permission flags) are user-configurable per harness and default to empty.

### 3.1 Model and Reasoning Cache Contract

Live model and reasoning lists discovered from agent CLIs are cached under `<home>/chat/models_cache.json`.

1. **TTL (Time to Live)**: Default TTL is 10 minutes (`DEFAULT_CACHE_TTL = 600.0s`).
2. **Refresh Option**: The `--refresh` CLI option bypasses the cache and forces a live query to the harness CLI.
3. **Cache Key**: Keys include harness name, resolved executable path, probed version, and cache kind (`models` or `reasoning`), e.g. `codex:/bin/codex:1.0:models`.
4. **Atomic Writes**: Writes to cache use a temporary file in `<home>/chat/` replaced atomically via `os.replace`.
5. **Stale on Failure**: When a live query to the harness CLI fails or times out, an existing stale cache entry is used if available. In this case, `source` remains `"live"` while `note` reports the fallback condition (e.g. `"cached, refresh failed: <error>"`). If no cache exists, the driver falls back to built-in static models with `source: "static"`.

---

## 4. Detection

Detection discovers CLIs without requiring manual configuration:
- Checks system `PATH` via standard path resolution.
- Checks well-known user directories:
  - Linux / macOS: `~/.local/bin`, `~/.cargo/bin`, `~/.npm-global/bin`, `/usr/local/bin`, `/opt/homebrew/bin`
  - Windows: `%LOCALAPPDATA%`, `%APPDATA%\npm`, `%USERPROFILE%\.cargo\bin`
- Verifies execution by running `<cli> --version` with a bounded timeout (2.0s). Never hangs.
- Reports `detected: bool`, `path: str | None`, `version: str | None`.

### 4.1 Sign-in Fields (`login_hint`, `last_turn`)

Decided in D-99.

Sign-in state is not probed: detection stays the `--version` call above, and vth never runs a login or status command of a harness CLI. Each `vt.chat.harnesses.v1` row (and the `vt.chat.harness_set.v1` result, which is the same row) carries two more fields:

- `login_hint: string | null`: the command a person runs on the PC to sign the harness in. It is shown and copied, never run by vth. Only three harnesses have one: `codex` → `codex login`, `grok` → `grok login --device-code`, `devin` → `devin auth login`. Every other harness has `null` until its driver card verifies a command.
- `last_turn: {ok: boolean, at: string, code: string | null, message: string | null} | null`: the stored outcome of the harness's last `chat send` turn. `at` is RFC 3339 UTC (`2026-11-30T09:15:00Z`). `null` when no turn was recorded.

Which turns are recorded:
1. Only a turn that reached the driver on a known, detected and enabled harness. A usage error, an unknown session, a harness that is not detected or is disabled, and a bot or schedule refusal record nothing.
2. A turn that ends with a result records `{ok: true, code: null, message: null}`.
3. A failed turn records `ok: false` and `code`, the error code of the CLI's error envelope (for example `CONFIG_ERROR`); an error that is not a vth error records `INTERNAL`.
4. A cancelled or interrupted turn changes nothing. A turn is also interrupted when vth cannot write a `delta` event, for example when the program reading `--ndjson` closes the pipe: the harness did not fail.

`message` holds only wording written by vth, otherwise `null`; it is never prompt, output or CLI text. It is built again from this fixed list of sentences, the current harness id `<h>` and one bounded number `<n>` (`-?[0-9]{1,6}`, or `[0-9]{1,6}(.[0-9]{1,3})?` for seconds):
- `Harness '<h>' exited with code <n>`
- `Harness '<h>' timed out after <n>s`
- `Harness '<h>' failed`
- `Harness '<h>' error`
- `Failed to start harness '<h>'`
- for `devin` only: `Devin CLI exited with code <n>` and `Devin is not logged in. Run 'devin auth login' to authenticate.`

The error's text only chooses the sentence: it must start with the sentence for the current harness id, followed by `:` or the end of the text (the login sentence must match exactly, and `Failed to start harness` must name the harness's resolved path). No other character is copied, so a CLI text that imitates a sentence of another harness, or carries a longer number, stores `null`. A message is at most 200 characters. The error code is always kept.

Storage: `<home>/chat/harness_status.json`, an object `{"<harness>": <last_turn>}`, written atomically like `harnesses.json` (§3 rule 2) through a temporary file `harness_status.json.tmp.<random>` in the same folder. It is a record, not configuration:
- A missing, unreadable or malformed file (not JSON, not UTF-8, larger than 1 MiB, not an object, an unknown harness name or an entry of the wrong shape) reads as empty, and the next recorded turn rewrites it.
- Reading checks a stored `message` the same way: anything that is not exactly one of the sentences above for that row's harness (an old or hand-edited file) reads as `null`, and the row keeps its shape.
- Writing or reading it never changes a turn: when the folder is not writable or the disk fails, the turn's result, exit code and output are unchanged and `chat harnesses list` still lists every row.
- Two sends in one process (the gateway) are serialised by a lock. Two processes that finish turns at the same time can lose one harness's update: the last writer wins.

---

## 5. Storage Contract (`chat.sqlite3`)

Chat sessions and message history are kept in SQLite at `<home>/chat/chat.sqlite3`.
Chat data is strictly local and private.

### Database Tables

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    conversation_id TEXT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    usage TEXT
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
```

### Search
Full-text search indexing is implemented using SQLite `FTS5` virtual tables over `messages(content, session_id)`.
If `FTS5` is unavailable in the Python SQLite build, search gracefully falls back to `LIKE %query%`.

---

## 6. Send & Streaming Event Contract

When a user sends a prompt, Vector Trading Harness passes the user's text unchanged to the agent CLI without any system prompt, prefix, or templating.

When invoked with `--ndjson` or via `POST /api/v1/cli/stream`, `vth chat send` emits NDJSON events. The gateway stream carries `delta` with or without `--ndjson` in the argv. On the command line `delta` is printed only with `--ndjson`; plain output stays the reply text and `--json` output stays one JSON document:
1. `{"event": "start", "session": {...}}`
2. `{"event": "delta", "text": "..."}` (partial response tokens/chunks)
3. `{"event": "result", "ok": true, "schema": "vt.chat.send.v1", "data": {"session": {...}, "message": {...}, "conversation_id": "...", "usage": {...}}}`

If cancelled, child processes are terminated, emitting:
- `{"event": "cancelled"}`
- `{"event": "error", "ok": false, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "..."}}`

### 6.1 Claude Code Protocol

Claude Code (`claude`) is driven via non-interactive print mode with NDJSON event streaming:

```bash
claude -p "<text>" [--model <model>] [--effort <level>] [--resume <session-id>] --verbose --output-format stream-json --include-partial-messages [extra_args]
```

Key protocol characteristics:
- **Print mode constraints**: When using `-p` / `--print`, `--output-format stream-json` requires `--verbose`.
- **Session management & resume**: Claude Code assigns a UUID `session_id` arriving in the initial `{"type": "system", "subtype": "init", "session_id": "..."}` event and in the final `{"type": "result", "session_id": "..."}` event. Vector Trading Harness captures this identifier as `conversation_id`. Follow-up messages in the same session resume the conversation by passing `--resume <session-id>`.
- **Streaming token deltas**: When `--include-partial-messages` is enabled, partial text chunks arrive as:
  `{"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "..."}}}`
  These are mapped directly into Vector Trading Harness `delta` events (`{"event": "delta", "text": "..."}`).
- **Message completion**: An `assistant` message event `{"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}}` provides a fallback full text when token deltas are not emitted.
- **Turn completion & usage**: The final event is `{"type": "result", "subtype": "success", "is_error": false, "result": "...", "session_id": "...", "total_cost_usd": ..., "usage": {...}}`. It provides the finalized response text, token counts (`input_tokens`, `output_tokens`, cache read/write tokens), and dollar cost.
- **Error handling**: When an error occurs (such as an invalid model name or API failure), Claude Code outputs `{"type": "result", "is_error": true, "result": "..."}` and exits with a non-zero code. The driver surfaces the error description from `result` or `stderr` as a `ConfigError`.
- **Model Discovery & Reasoning**: Claude Code provides no non-interactive command to enumerate models, so the list is static (`source: "static"`): the four family aliases, smartest first: `fable`, `opus`, `sonnet`, `haiku` (each alias points at the latest model of its family; any other id can still be typed as a custom model). Reasoning follows the model's family (`CLAUDE_FAMILY_REASONING`): the current model of every family accepts `low`, `medium`, `high`, `xhigh`, `max` (read from the CLI's own model table), passed as `--effort <level>`; a custom id falls back to the same list.

### 6.2 Codex Protocol

> **Status:** the event names below come from the CLI's documentation and canned tests. They have **not** been verified against a signed-in `codex`.

The Codex driver integrates with the OpenAI Codex CLI (`codex`) non-interactive execution mode:

- **Invocation**:
  - New session: `codex exec --json --skip-git-repo-check [-m <model>] [-c model_reasoning_effort="<level>"] [extra_args...] <prompt>`
  - Resume session: `codex exec resume --json --skip-git-repo-check [-m <model>] [-c model_reasoning_effort="<level>"] [extra_args...] <thread_id> <prompt>`
  - The `--skip-git-repo-check` flag is included by default because chat sessions execute in the user's data directory outside a Git repository.
  - User prompt text is passed directly as an argument, unchanged, without system prompt prefixes or templating.
- **JSONL Event Stream**:
  - `thread.started` / `session_meta`: extracts the unique `thread_id` (recorded as `conversation_id` for session persistence and subsequent resume turns).
  - `item/agentMessage/delta`, `agent_message_delta`, `item.delta`, `text_delta`: emitted as `{"event": "delta", "text": "..."}` streaming chunks.
  - `item.completed`: emits completed assistant message content (`agent_message`, `assistant_text`) if not already streamed via deltas; non-assistant items (`reasoning`, `tool`, `command_execution`, `userMessage`) are ignored.
  - `turn.completed`: captures token usage statistics (`input_tokens`, `output_tokens`, cached_input_tokens`).
  - `error` / `turn.failed`: captures fatal errors, non-zero process exits, and refusal messages.
- **Model Discovery**:
  - Live query: `codex debug models` outputs the model catalog containing model slugs, descriptions, and per-model `supported_reasoning_levels` (`source: "live"`).
  - Offline fallback: Reads from `~/.codex/models_cache.json` if debug models is unavailable offline.
  - Static fallback: Standard default models (`gpt-6.1-sol`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-5.6-sol`, `gpt-5.4`, etc.).
- **Reasoning**:
  - Config key `model_reasoning_effort` passed as `-c model_reasoning_effort="<level>"`.
  - Levels per model from catalog (`low`, `medium`, `high`, `xhigh`, `max`, `ultra`).
- **Cancellation**:
  - Processes terminate gracefully on `CancelToken`, `VT_CANCEL_FILE` appearance, or invocation timeout via process group signal termination (`terminate_process_tree`).

---

## 7. Command Inventory

All commands are in the `vth chat` group. Every command supports `--json` and `--ndjson`.
All commands are callable via the gateway (`G`). `send` supports streaming (`S`).

| Command | Schema | G | S | Description |
|---|---|---|---|---|
| `vth chat harnesses` | `vt.chat.harnesses.v1` | G | | List detected and configured harnesses |
| `vth chat harnesses set <name>` | `vt.chat.harness_set.v1` | G | | Configure harness path, default model, enabled state, extra args |
| `vth chat models <harness> [--refresh]` | `vt.chat.models.v1` | G | | List models supported by the harness |
| `vth chat reasoning <harness> [--model M] [--refresh]` | `vt.chat.reasoning.v1` | G | | List reasoning levels supported by the harness |
| `vth chat sessions list` | `vt.chat.sessions.list.v1` | G | | List stored chat sessions |
| `vth chat sessions show <id>` | `vt.chat.sessions.show.v1` | G | | Show session detail and message history |
| `vth chat sessions new` | `vt.chat.sessions.new.v1` | G | | Create a new chat session |
| `vth chat sessions rename <id> <title>` | `vt.chat.sessions.rename.v1` | G | | Rename a session |
| `vth chat sessions delete <id>` | `vt.chat.sessions.delete.v1` | G | | Delete a session and its messages |
| `vth chat search <query>` | `vt.chat.search.v1` | G | | Search across stored sessions and messages |
| `vth chat send <session|--new> <text>` | `vt.chat.send.v1` | G | S | Send text to a harness session, streaming output (`-` for stdin) |

---

## 8. Living Checklist

- [x] CHAT-01: Spec 29 and Decision D-74
- [x] CHAT-02: Core chat service (harness registry, detection, config JSON, SQLite store, Antigravity driver)
- [x] CHAT-03: `vth chat` CLI commands and tests in `tests/cli/test_chat.py`
- [x] CHAT-04: Web UI Chat page (`web/src/pages/Chat.tsx`), API client wrappers, Vitest tests
- [x] CHAT-05: Terminal UI Chat screen (`apps/tui`) and TestBackend unit tests
- [x] CHAT-06: Verification, command allow-list export, and live smoke test
- [x] CHAT-07: Claude Code driver (detection, models, streaming send with session resume, tests)
- [x] CHAT-08: oh-my-pi driver (omp) integration, protocol definition, and unit tests
- [x] CHAT-09: Codex driver (CLI discovery, models cache/defaults, exec/resume JSONL streaming, cancellation)
- [x] CHAT-10: OpenCode driver (opencode run/models, streaming JSON protocol, session resume, unit tests)
- [x] CHAT-11: Live model and reasoning lists with static fallback and cache (Spec 29, Issue #34)
- [x] CHAT-12: GLM Code / Z.ai investigation and harness routing specification (Issue #40)
- [x] CHAT-13: Grok Build driver (grok -p/models, streaming JSON protocol, session resume, unit tests) (Spec 29, Issue #39)
- [x] CHAT-14: Qwen Code driver (qwen) integration, protocol definition, and unit tests (Spec 29, Issue #38)
- [x] CHAT-15: Devin (Windsurf) driver (devin print/models, streaming protocol, session resume, unit tests) (Issue #37)
- [x] HUI-01a/HUI-01b: `login_hint` and `last_turn` on harness rows, `harness_status.json`, `delta` on every gateway stream (§4.1, §6, D-99; Issues #504, #505)
- [ ] HUI-01c/HUI-01d: web, desktop and phone chat that show these fields and send without `--ndjson` from the web (Issue #278)

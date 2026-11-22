# Spec 30: Mobile Remote Companion App

| | |
|---|---|
| **Status** | Ready. Living checklist: tick a box in the change that completes it. |
| **Milestone** | M4 (Mobile client & remote server), M5 |
| **Decisions** | [D-75](24_DECISIONS_AND_OPEN_QUESTIONS.md) (mobile companion app as remote), [D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the CLI is the one interface), [D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md) (gateway transport) |
| **Code** | `vector_trading/services/remote/`, `vector_trading/cli/commands/remote.py`, `vector_trading/server/`, `apps/mobile/` |
| **Related** | [28 CLI as core interface](28_CLI_CORE_AND_CLIENTS.md), [29 Chat harnesses](29_CHAT_HARNESSES.md), [13 CLI](13_CLI.md), [15 Paper trading](15_PAPER_TRADING.md), [19 Coding rules](19_CODING_RULES.md), [20 Testing](20_TESTING_AND_QUALITY.md) |

---

## 1. Goal and Overview

VectorTrading enables researchers and quantitative traders to monitor long-running backtests,
observe live paper trading execution, inspect alpha definitions and datasets, and communicate with
local coding agent CLIs directly from a mobile device (iOS and Android).

The core design principle is: **the phone is a remote viewer and conversational controller; the workstation (PC) does all the work.**

```
 +-------------------------------------------------------------------------+
 |                           Mobile Companion App                          |
 |            (Expo / React Native + TypeScript, iOS & Android)            |
 |                                                                         |
 |  [Home]       [Runs]       [Alphas & Data]       [Paper]       [Chat]   |
 +------------------------------------+------------------------------------+
                                      |
                                      | HTTP(S) over private LAN / VPN (Tailscale/WireGuard)
                                      | Authorization: Bearer <revocable_device_token>
                                      v
 +-------------------------------------------------------------------------+
 |                      Workstation Gateway (PC Server)                     |
 |                           `pbt serve --remote`                          |
 |                                                                         |
 |  +-------------------------------------------------------------------+  |
 |  | Security & Auth Layer:                                            |  |
 |  | • Token authentication (SQLite: devices, pair_codes)             |  |
 |  | • Scope enforcement: `mobile` allow-list (blocks `--home`, etc.)   |  |
 |  | • Audit logging (<home>/remote/audit.log)                         |  |
 |  +---------------------------------+---------------------------------+  |
 |                                    |                                    |
 |                                    | In-process CLI runner              |
 |                                    v                                    |
 |  +-------------------------------------------------------------------+  |
 |  | CLI Core (`vector_trading.cli.runner`)                            |  |
 |  | • Runs, Alphas, Datasets, Profiles, Paper Trading                 |  |
 |  | • Chat Harness Drivers (`pbt chat` -> local agent CLIs)           |  |
 |  +-------------------------------------------------------------------+  |
 +-------------------------------------------------------------------------+
```

### Key Principles

1. **Workstation Heavy, Mobile Light**:
   All dataset storage, backtesting simulations, optimization engines, live paper trading state,
   and agent CLI execution environments reside strictly on the user's workstation. The phone runs
   only the thin client UI.
2. **One-Time Pairing & Revocable Tokens**:
   The phone pairs with the workstation once using a short-lived one-time code or QR code (`vtpair://`).
   Upon successful redemption, the mobile app receives a persistent, revocable device token stored
   in platform-level secure hardware storage (`expo-secure-store`).
3. **Private Network Default**:
   Remote connectivity is intended over encrypted virtual private networks (such as Tailscale or
   WireGuard) or trusted local area networks (LAN). The server refuses to bind to public IP addresses
   by default.
4. **Strict Scope Allow-List (`mobile`)**:
   The phone is restricted to watching data and chatting with agents. It cannot edit alpha files,
   download or delete datasets, launch backtests or optimizations, start paper trading sessions,
   or modify agent harness configurations. Path-valued options and filesystem flags (`--home`, `--db`)
   are rejected at the gateway.
5. **Architectural Independence**:
   The mobile remote pattern stands alone as an open remote control architecture for a desktop
   quantitative workspace. It does not depend on external proprietary servers, cloud relays, or
   push notification vendors.

---

## 2. Architectural Decisions (M-1 through M-9)

| # | Decision | Rationale |
|---|---|---|
| **M-1** | **App framework: Expo (React Native) + TypeScript strict, `expo-router`, `expo-secure-store`.** | Enables a unified codebase for iOS and Android with strict typing. The app can be bundled and tested (`expo export`) on headless Linux environments without requiring macOS, Xcode, or the Android SDK on the build machine. |
| **M-2** | **The phone communicates exclusively through the existing CLI gateway (`POST /api/v1/cli`, `/cli/stream`, `/cli/{id}/cancel`).** | Complies with decision [D-69](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the CLI is the one public interface). The phone does not import Python services or call private REST endpoints; all actions run as `pbt` commands returning standardized envelopes. |
| **M-3** | **Remote mode is strictly opt-in (`pbt serve --remote`).** | Standard `pbt serve` and `pbt ui` continue to bind to loopback (`127.0.0.1`) without authentication ([D-56](24_DECISIONS_AND_OPEN_QUESTIONS.md)). Remote mode must be explicitly activated by the user from the terminal. |
| **M-4** | **In remote mode, every `/api/v1/*` endpoint and static route requires `Authorization: Bearer <token>`.** | Prevents unauthenticated access on shared local networks. The only exception is the pairing endpoint `POST /api/v1/remote/pair`. `GET /healthz` returns a reduced non-sensitive payload when remote mode is active. |
| **M-5** | **Device tokens carry an explicit permission scope (`mobile`).** | Version 1 issues exclusively `mobile` scoped tokens. The gateway enforces a strict command and option allow-list, rejecting unlisted subcommands, options, and filesystem manipulation flags with HTTP 403 `FORBIDDEN_COMMAND`. |
| **M-6** | **The server refuses to bind to public routable IP addresses unless `--allow-public` is explicitly provided.** | Prevents inadvertent exposure of the workstation to the public internet. Permitted default interfaces are loopback, RFC 1918 private LANs, and CGNAT subnets (`100.64.0.0/10` used by private VPN meshes). |
| **M-7** | **Transport security relies on private network encryption in v1, with optional pinned TLS.** | VPN meshes (Tailscale, WireGuard) provide end-to-end WireGuard encryption. On unencrypted plain LANs, an optional self-signed TLS certificate (`pbt serve --remote --tls`) with fingerprint pinning (`fp=`) protects against LAN sniffing. |
| **M-8** | **No push notifications and no cloud relay in v1.** | Push notifications and cloud relays require third-party servers, developer accounts, and centralized infrastructure, violating user privacy and local-first autonomy. Direct peer-to-peer / private mesh connection is used. |
| **M-9** | **Mobile clients cannot alter agent harness configuration.** | Harness configurations (Spec 29) allow setting `extra_args` which execute arbitrary CLI flags and shell arguments on the workstation. To prevent arbitrary code execution from a compromised mobile device, `chat harnesses set` is strictly forbidden. |

---

## 3. Pairing and Sessions

### 3.1 Server-Side Database Schema

Pairing codes and registered devices are stored on the workstation in SQLite at `<home>/remote/remote.sqlite3`.
The database is accessed concurrently by both the `pbt remote` CLI process and the `pbt serve --remote` server process.

```sql
CREATE TABLE IF NOT EXISTS pair_codes (
    id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    created TEXT NOT NULL,
    expires TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    label TEXT
);

CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    platform TEXT NOT NULL,
    scope TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    created TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_ip TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_pair_codes_hash ON pair_codes(code_hash);
CREATE INDEX IF NOT EXISTS idx_devices_token_hash ON devices(token_hash);
```

Security and integrity rules:
- **Hash Storage Only**: Cleartext pairing codes and bearer tokens are never written to disk or logs. Only SHA-256 digests (`code_hash` and `token_hash`) are persisted.
- **Constant-Time Verification**: Verification of candidate hashes against database records uses constant-time string comparison (`hmac.compare_digest`) to prevent timing side-channels.
- **Atomic Single-Use**: Consuming a pairing code marks `used = 1` within an atomic transaction. A code cannot be redeemed twice.

### 3.2 Pairing Flow

```
 Workstation (PC CLI)                       Mobile App (Phone)                  Workstation (Server)
 --------------------                       ------------------                  --------------------
 `pbt remote pair`
   |-- Generates 8-char code (e.g. ABCD-EFGH)
   |-- Inserts SHA-256 hash into SQLite
   |-- Prints code, vtpair:// URI, & ASCII QR
                                                    |
                                    Scan QR / Deep Link / Manual Entry
                                    (User verifies server name & IP)
                                                    |
                                                    |-- POST /api/v1/remote/pair --------> Validate code hash,
                                                    |   {"code": "ABCDEFGH", ...}          check expiry,
                                                    |                                      mark used = 1,
                                                    |<-- 200 OK --------------------------- issue token,
                                                    |    {"token": "...", "device_id":...} record device
                                                    |
                                    Store token in expo-secure-store
                                                    |
                                                    |-- GET /api/v1/remote/me -----------> Validate Bearer token,
                                                    |   Authorization: Bearer <token>      update last_seen & last_ip
                                                    |<-- 200 OK {device_id, server:...} -- Return device metadata
```

1. **Code Generation on PC**:
   Running `pbt remote pair [--ttl 300] [--name LABEL]` generates a cryptographically secure 8-character code
   using Crockford base32 (excluding ambiguous characters `I`, `L`, `O`, `U`).
   Format displayed: `ABCD-EFGH`.
   Valid for `--ttl` seconds (default 300, minimum 60, maximum 3600).
   The CLI outputs:
   - Formatted pairing code
   - Pairing URI: `vtpair://<host>:<port>?code=ABCDEFGH&name=<server_name>[&fp=<fingerprint>]`
   - Terminal ASCII QR code rendering the URI
2. **Redemption from Mobile**:
   The user scans the QR code, taps a deep link, or enters the host, port, and code manually.
   The mobile app issues:
   `POST /api/v1/remote/pair`
   ```json
   {
     "code": "ABCDEFGH",
     "device_name": "Kim's iPhone",
     "platform": "ios"
   }
   ```
3. **Response and Token Issuance**:
   On success, the server responds with HTTP 200:
   ```json
   {
     "device_id": "d_8f9a2b1c",
     "token": "vtr_9xK2mP4qL7vR1wT8yU3oI6nB5cD4eF7gH0jM2k",
     "scope": "mobile",
     "server": {
       "name": "workstation-ubuntu",
       "version": "0.1.0",
       "home_label": "~/trading-data"
     }
   }
   ```
   The token is 43 URL-safe base64 characters generated from 32 cryptographically secure random bytes.
4. **Secure Storage**:
   The mobile app stores `{host, port, token, device_id, server_name}` in `expo-secure-store`.
   The token is never stored in `AsyncStorage`, never written to console output, and never transmitted in URL query strings.
5. **Subsequent API Invocations**:
   All further requests transmit `Authorization: Bearer <token>`.
   If the token is invalid or revoked, the server responds with 401 `UNAUTHORIZED`. The mobile client clears
   stored credentials and transitions immediately to the Pair screen.
6. **Device Introspection**:
   `GET /api/v1/remote/me` returns current device information and server metadata:
   ```json
   {
     "device_id": "d_8f9a2b1c",
     "name": "Kim's iPhone",
     "platform": "ios",
     "scope": "mobile",
     "created": "2026-11-22T04:30:00Z",
     "server": {
       "name": "workstation-ubuntu",
       "version": "0.1.0",
       "home_label": "~/trading-data"
     }
   }
   ```
7. **Unpairing from Mobile**:
   `POST /api/v1/remote/unpair` marks the calling device as `revoked = 1` in the workstation database. The app
   deletes the local token from `expo-secure-store` and navigates to the Pair screen.
8. **Revocation from Workstation**:
   The user can run `pbt remote devices` to view all paired devices and `pbt remote revoke <device_id|--all>`
   to instantly invalidate access. Token lookups check the database directly or use an in-memory cache
   with a maximum TTL of 2 seconds.

### 3.3 Error Envelopes and Standard Codes

All server errors follow the standard VectorTrading error envelope ([Spec 13](13_CLI.md) section 3.3):
```json
{
  "ok": false,
  "schema": "vt.error.v1",
  "error": {
    "code": "<ERROR_CODE>",
    "message": "<Human-readable explanation>",
    "details": {}
  }
}
```

| HTTP Status | Error Code | Condition & Behavior |
|---|---|---|
| `401 Unauthorized` | `UNAUTHORIZED` | Missing `Authorization` header, invalid token, or token has been revoked. Mobile client clears stored credentials and routes to Pair. |
| `401 Unauthorized` | `PAIR_CODE_INVALID` | Pairing code does not exist, has already been used, or has expired. A single uniform message is returned for all three conditions to prevent enumeration attacks. |
| `429 Too Many Requests` | `PAIR_RATE_LIMITED` | More than 5 failed pairing attempts within 60 seconds from the same client IP address. The IP is locked out from pairing for 60 seconds. |
| `403 Forbidden` | `FORBIDDEN_COMMAND` | Requested command or option is not permitted under the `mobile` scope allow-list. `details.command` contains the rejected command path. |

---

## 4. The `mobile` Scope Allow-List

The `mobile` scope defines the exact commands and CLI options accessible from a paired phone.
It is enforced as pure data in `vector_trading/services/remote/scopes.py`.

The gateway inspects the incoming `argv` array from `POST /api/v1/cli` and `POST /api/v1/cli/stream`, resolves
the command against the parsed CLI command registry (`vector_trading.cli.runner.REGISTRY`), and validates each option.

### 4.1 Permitted Commands and Options

The options below are the real options of the commands (checked against `pbt <command> --help`). The output options `--json`, `--ndjson` and `--quiet` are always allowed; `--home`, `--db`, `--help` and every option not listed are rejected. When a command gains an option, the allow-list does not change until the option is added here on purpose; a test walks the whole command registry and fails for a command that is neither allowed nor refused explicitly.

| Group | Command | Allowed Options | Behavior / Notes |
|---|---|---|---|
| **runs** | `runs list` | `--alpha`, `--dataset`, `--profile`, `--kind`, `--state`, `--sort`, `--asc`, `--page`, `--page-size` | Read-only run catalog |
|  | `runs show` | `<run_id>` | Run metadata and performance metrics |
|  | `runs series` | `<run_id>`, `--what`, `--max-points`, `--symbol`, `--page`, `--page-size` | Equity and drawdown time series |
|  | `runs steps` | `<run_id>`, `--sort`, `--min-trades`, `--page`, `--page-size` | Optimization step combinations |
| **alphas** | `alphas list` | none | Read-only alpha list |
|  | `alphas show` | `<name>` | Alpha parameters and metadata |
|  | `alphas source` | `<name>` | Monospace code viewer (read-only) |
|  | `alphas library` | none | Alpha library summary |
|  | `alphas pool` | `--run`, `--no-suggest` | Equal-weight pool correlation |
| **profiles** | `profiles list` | none | Installed market profiles |
|  | `profiles show` | `<name>` | Profile details |
|  | `profiles calendar` | `<name>` | Trading days and holiday schedule |
| **data** | `data list` | none | Downloaded dataset catalog |
|  | `data show` | `<id>` | Dataset metadata and schema |
|  | `data preview` | `<id>`, `--symbol`, `--limit` | Table preview rows |
|  | `data query` | `<id>`, `--columns`, `--symbols`, `--from`, `--to`, `--filters`, `--sort`, `--desc`, `--offset`, `--limit` | Filtered dataset query |
|  | `data stats` | `<id>`, `--symbols`, `--from`, `--to` | Statistical summary of columns |
|  | `data values` | `<id>`, `--query`, `--limit` | Unique values |
|  | `data bars` | `<id>`, `--from`, `--to`, `--max-points` | Historical bar inspection |
| **paper** | `paper status` | none | Current execution status |
|  | `paper table` | `--limit` | Orders, positions, and trades |
|  | `paper signal` | none | Current alpha signal values |
|  | `paper pause` | none | Pauses simulated broker (confirm modal) |
|  | `paper resume` | `--clear-breaker` | Resumes simulated broker (confirm modal) |
|  | `paper stop` | `--flatten` | Stops session cleanly (confirm modal) |
| **chat** | `chat harnesses` | none | Discovered coding agent CLIs (read-only) |
|  | `chat models` | `<harness>`, `--refresh` | Model catalog for selected harness |
|  | `chat reasoning` | `<harness>`, `--model`, `--refresh` | Supported reasoning/thinking levels |
|  | `chat sessions list` | `--limit` | Conversation session list |
|  | `chat sessions show` | `<session_id>` | Message history of a session |
|  | `chat sessions new` | `--harness`, `--model`, `--reasoning`, `--title` | Create new conversation session |
|  | `chat sessions rename` | `<session_id>`, `<title>` | Rename existing session |
|  | `chat sessions delete` | `<session_id>` | Delete conversation session |
|  | `chat search` | `<text>`, `--limit` | Full-text conversation search |
|  | `chat send` | `<target>` (a session id, or `--new`), `<text>` (or `-` for stdin), `--new`, `--harness`, `--model`, `--reasoning` | Streamed prompt execution |
| **meta** | `version` | none | Version information |

### 4.2 Prohibited Commands and Options

Any command or option not explicitly in the allow-list is rejected with HTTP 403 `FORBIDDEN_COMMAND`.
Specifically:
1. **Global Filesystem and Home Manipulation**:
   `--home` and `--db` are globally forbidden. No request from mobile can point the server to alternative
   directories or databases.
2. **Path-Valued Options**:
   Any option accepting a file path (e.g. `--file`, `--output`, `--dir`) is prohibited.
3. **Execution & Authoring Commands**:
   - `backtest`, `compare`, `optimize`, `check` (heavy computing must be initiated from desktop)
   - `data download`, `data refresh`, `data import`, `data delete`, `data merge`, `data live`, `data sample`, `data inspect`, `data validate`
   - `alphas new`, `alphas save`, `alphas delete`, `alphas lint`, `alphas validate`, `alphas suggest-name`
   - `editor complete`, `editor hover`, `editor signature`
   - `ohlcv catalog`, `ohlcv query`, `ohlcv bars`, `ohlcv panel`, `ohlcv delete`, `ohlcv sync`
   - `paper start` (initiating paper sessions requires desktop terminal configuration)
   - `chat harnesses set` (tampering with agent binaries or `extra_args` is blocked per M-9)
   - `doctor`, `config show`
   - `serve`, `ui`, `tui`
   - `remote pair`, `remote devices`, `remote revoke`, `remote status` (management commands only available locally on PC)

### 4.3 Streaming and Call Isolation

- Streaming calls (`POST /api/v1/cli/stream`) return NDJSON events matching Spec 13 and Spec 29 (`start`, `delta`, `progress`, `result`, `error`).
- A streaming call can be cancelled via `POST /api/v1/cli/{call_id}/cancel`.
- **Call Ownership**: The gateway records the `device_id` that initiated each `call_id`. Cancellation requests
  from any other device or unauthenticated caller are rejected with 403 `FORBIDDEN_COMMAND`.

---

## 5. Remote-Mode Server (`pbt serve --remote`)

### 5.1 CLI Invocation

```bash
pbt serve --remote [--host auto|ADDR] [--port 8765] [--name NAME] [--allow-public] [--pair] [--tls]
```

- `--host auto` (default when `--remote` is specified): Automatically detects network interfaces.
  Priority order:
  1. Tailscale / CGNAT IPv4 address (`100.64.0.0/10`)
  2. First private LAN IPv4 address (RFC 1918)
  3. Loopback address (`127.0.0.1`)
- `--port 8765` (default 8765): Port to bind.
- `--name NAME`: Human-readable label for this workstation (defaults to the system hostname). Displayed
  in the mobile pairing screen and header.
- `--allow-public`: Explicit override required if binding to a public IP, `0.0.0.0`, or `::`.
- `--pair`: Automatically creates a fresh pairing code on startup and displays the ASCII QR code in the terminal.
  Also triggered automatically if zero devices are currently registered in `remote.sqlite3`.
- `--tls`: Enables optional self-signed TLS certificate generation and HTTPS serving.

### 5.2 Address Binding Policy (Decision M-6)

The server enforces address safety via a pure validation function `is_private_or_local_address(ip_str) -> bool`:

```
 Permitted without --allow-public:
 • Loopback: 127.0.0.0/8, ::1
 • RFC 1918 Private LAN: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16
 • CGNAT / Tailscale VPN: 100.64.0.0/10
 • Link-Local: 169.254.0.0/16, fe80::/10
 • IPv6 Unique Local Address (ULA): fc00::/7

 Prohibited without --allow-public:
 • Wildcard all-interfaces: 0.0.0.0, ::
 • Globally routable public IPv4 and IPv6 addresses
```

If an address fails this check and `--allow-public` is omitted, the server aborts with exit code 2 and prints:
```
Error [ADDRESS_NOT_PRIVATE]: Refusing to bind public address 203.0.113.19 without --allow-public.
Fix: Use a private VPN (Tailscale/WireGuard), a LAN address, or pass --allow-public if intentional.
```

### 5.3 Server State File (`server.json`)

When starting in remote mode, the server creates `<home>/remote/server.json`:
```json
{
  "pid": 48210,
  "host": "100.115.92.45",
  "port": 8765,
  "started": "2026-11-22T04:25:00Z",
  "name": "workstation-ubuntu",
  "tls": false,
  "cert_fp": null
}
```
This file is removed cleanly when the server terminates. CLI commands (`pbt remote pair`, `pbt remote status`)
read `server.json` to automatically discover the running host, port, and security parameters without requiring
the user to manually type `--host` or `--port`.

### 5.4 Terminal Startup Banner

On startup, `pbt serve --remote` writes an informative banner to `stderr`:
```
========================================================================
VectorTrading Remote Server
Server Name: workstation-ubuntu
Listening:   http://100.115.92.45:8765
Network:     VPN (Tailscale / CGNAT encrypted)
Devices:     1 active device paired

Pairing Code: ABCD-EFGH (valid for 5 minutes)
Pairing URL:  vtpair://100.115.92.45:8765?code=ABCDEFGH&name=workstation-ubuntu

Scan QR code from the VectorTrading mobile app:
█████████████████████████████
█████████████████████████████
████ ▄▄▄▄▄ █▀▄█ ▄█ ▄▄▄▄▄ ████
████ █   █ █▀ █▄██ █   █ ████
████ █▄▄▄█ █▀██ ██ █▄▄▄█ ████
████▄▄▄▄▄▄▄█▄█ ▀▄█▄▄▄▄▄▄▄████
████ ▀▄▀▀▄█ ▀▀▀█▀▀█▄▀▄ ▄ ████
████ █▄█ █▄▀█▀▄ ▀█ ▄ ▄▀█ ████
████▄▄▄▄▄▄▄█ ▀ ▄█▀ █▀█ █ ████
████ █   █ █ █ █ █ █▄█ █ ████
████ █▄▄▄█ █▄ █▄▀▀█ ▄▄ █ ████
█████████████████████████████
█████████████████████████████
========================================================================
```

---

## 6. CLI Management Commands (`pbt remote`)

The `pbt remote` command group manages pairing codes, registered devices, and server status from the workstation.
These commands are marked `gateway=False` and can never be invoked from the mobile client.

### 6.1 `pbt remote pair`
Creates a one-time pairing code.
```bash
pbt remote pair [--ttl 300] [--name LABEL] [--json]
```
- Reads host and port from `<home>/remote/server.json`. If no server is running, reports a clear error advising
  to start `pbt serve --remote`.
- `--json` outputs `vt.remote.pair.v1` envelope containing `code`, `url`, `expires`, and `ttl_seconds`.

### 6.2 `pbt remote devices`
Lists registered mobile devices.
```bash
pbt remote devices [--json]
```
Default text output:
```
ID          NAME          PLATFORM  SCOPE   CREATED           LAST SEEN         LAST IP        STATUS
d_8f9a2b1c  Kim's iPhone  ios       mobile  2026-11-22 04:30  2026-11-22 04:45  100.115.92.50  active
d_3c4d5e6f  Pixel 8       android   mobile  2026-11-20 12:10  2026-11-21 18:22  192.168.1.104  revoked
```
`--json` outputs `vt.remote.devices.v1` containing the array of device records.

### 6.3 `pbt remote revoke`
Revokes access for a specific device or all devices.
```bash
pbt remote revoke <device_id|--all> [--json]
```
- Sets `revoked = 1` in `remote.sqlite3`.
- Any subsequent request using a revoked token is rejected immediately with HTTP 401 `UNAUTHORIZED`.

### 6.4 `pbt remote status`
Inspects remote server configuration and runtime health.
```bash
pbt remote status [--json]
```
Reports server PID, listening host and port, network encryption classification, certificate fingerprint (if TLS active),
active paired device count, and pairing rate-limit statistics.

---

## 7. Audit Logging

Every request received in remote mode is appended to `<home>/remote/audit.log` as a JSON Lines record.

```json
{"timestamp": "2026-11-22T04:35:12.345Z", "device_id": "d_8f9a2b1c", "command_path": "runs list", "ok": true, "duration_ms": 14, "client_ip": "100.115.92.50", "status_code": 200}
{"timestamp": "2026-11-22T04:36:01.120Z", "device_id": "d_8f9a2b1c", "command_path": "chat send", "ok": true, "duration_ms": 1840, "client_ip": "100.115.92.50", "status_code": 200}
{"timestamp": "2026-11-22T04:37:22.500Z", "device_id": "d_8f9a2b1c", "command_path": "backtest", "ok": false, "duration_ms": 2, "client_ip": "100.115.92.50", "status_code": 403}
```

### Privacy and Redaction Rules

1. **No Sensitive Command Arguments**: For `chat send`, argument values (prompt text) are strictly omitted from the log.
2. **No Message Content**: LLM response tokens, streaming deltas, and assistant output are never logged.
3. **No Credentials**: Bearer tokens, pairing codes, and authorization headers are never written to `audit.log`.

---

## 8. Mobile Application Architecture and Screens

The mobile application is located in `apps/mobile/` and built with Expo SDK, TypeScript (strict mode), and `expo-router`.

### 8.1 Technology Stack

- **Framework**: Expo (React Native managed workflow), `expo-router` for file-based navigation.
- **Secure Storage**: `expo-secure-store` for cryptographic hardware-backed storage of the device token.
- **Hardware Integrations**: `expo-camera` for QR code scanning; `expo-linking` for `vtpair://` deep linking.
- **Charts**: `react-native-svg` for performant, lightweight SVG equity and drawdown curves. No bloated charting libraries.
- **Streaming**: `expo/fetch` for streaming NDJSON chunks across chunk boundaries.
- **Testing**: Jest + `@testing-library/react-native` with Node HTTP mock servers.

### 8.2 Client Architecture

```
 apps/mobile/src/
 ├── api/
 │   ├── transport.ts       # Transport interface (run, stream, cancel) ported from web UI
 │   ├── store.ts           # ConnectionStore wrapping expo-secure-store
 │   ├── http.ts            # Authenticated HTTP transport & NDJSON stream decoder
 │   └── types.ts           # Strict TypeScript contracts for envelopes and schemas
 ├── connection/
 │   ├── provider.tsx       # Connection context: connected, reconnecting, offline, unauthorized
 │   └── health.ts          # Background health check ping & exponential backoff
 ├── components/
 │   ├── Button.tsx         # Accessible touch-target button
 │   ├── Card.tsx           # Standard container card
 │   ├── Badge.tsx          # Network status & encryption badge
 │   ├── Chart.tsx          # SVG equity/drawdown curve with touch scrub
 │   └── ErrorState.tsx     # Standard error display with retry action
 └── features/
     ├── pair/              # Pairing screen, camera QR scanner, link parser
     ├── home/              # Summary dashboard, server status, paper summary
     ├── runs/              # Run list, filtering, run detail, trade pagination
     ├── alphas/            # Alpha catalog and monospace source code viewer
     ├── data/              # Dataset catalog, preview, stats
     ├── paper/             # Live execution monitor & pause/resume/stop controls
     ├── chat/              # Agent CLI chat, model/reasoning picker, streaming deltas
     └── settings/          # Server metadata, theme switcher, diagnostics export
```

### 8.3 Screen Specifications (v1)

#### 1. Pair Screen (`/pair`)
- Primary view on first launch or when unauthenticated.
- Three entry paths:
  1. **Camera QR Scan**: Point camera at workstation terminal QR code (`expo-camera`).
  2. **Deep Link**: Tap `vtpair://` link received via private chat or email.
  3. **Manual Entry**: Form fields for Host, Port, and Pairing Code (`ABCD-EFGH`).
- **Encryption Badge**: Displays transport security state:
  - `VPN Encrypted` (green) if IP is within `100.64.0.0/10` (Tailscale) or private VPN.
  - `Loopback` (green) for `127.0.0.1`.
  - `Plain LAN - Not Encrypted` (amber warning) for standard RFC 1918 subnets without TLS.
  - `TLS Encrypted & Pinned` (green) when HTTPS with verified fingerprint is active.
- Confirmation dialog displaying Server Name and Host IP before initiating pair request.

#### 2. Home Screen (`/(tabs)/index`)
- Connection health banner (Server Name, Host, Ping latency, Network badge).
- Paper Trading quick glance card (running state, current equity, today's PnL).
- Recent Backtest Runs list (last 3 completed runs with Sharpe ratio and Total Return).

#### 3. Runs Screen (`/(tabs)/runs`)
- Infinite scroll list of runs with filter pills (Alpha name, State: completed/failed).
- Run Detail view:
  - Metric Summary Grid: Total Return, Annualized Return, Sharpe Ratio, Sortino Ratio, Max Drawdown, Calmar Ratio, Win Rate, Profit Factor.
  - Interactive SVG Chart: Equity curve and underwater drawdown curve with touch-scrub crosshair displaying date and value. Automatically downsamples large series to 300 points using largest-triangle-three-buckets or step downsampling.
  - Paginated Trades Table: Symbol, side, entry time, exit time, quantity, entry price, exit price, PnL, return %.
  - Run Compare (optional secondary sheet): Side-by-side metric comparison of two selected runs.

#### 4. Alphas & Datasets Screens (`/(tabs)/alphas`, `/(tabs)/datasets`)
- **Alphas**: Read-only catalog displaying name, status, registered tags, and description. Detail view renders alpha Python source code in a clean, syntax-highlighted monospace viewer with copy action.
- **Datasets**: Catalog of Parquet datasets with date range, symbols count, and bar size. Detail view shows column schema preview and summary statistics (`pbt data stats`).

#### 5. Paper Trading Screen (`/(tabs)/paper`)
- Live monitor polling `paper status`, `paper table`, and `paper signal` every 3 seconds while screen is visible.
- Displays: Strategy status badge (RUNNING, PAUSED, STOPPED), Portfolio Equity, Cash, Margin, Open Positions table (Symbol, Quantity, Avg Entry, Mark Price, Unrealized PnL), Open Orders table.
- **Execution Controls**:
  - `Pause`: Pauses order generation.
  - `Resume`: Resumes active execution.
  - `Stop`: Cleanly exits paper trading.
  - Each control is protected by an explicit confirmation dialog naming the target action and session.

#### 6. Chat Screen (`/(tabs)/chat`)
- Direct interaction with workstation coding agent CLIs ([Spec 29](29_CHAT_HARNESSES.md)).
- **Harness Selector**: Dropdown listing detected and enabled harnesses (e.g. `agy`, `claude`, `codex`, `omp`, `opencode`). Read-only; settings editing is disabled.
- **Model & Reasoning Pickers**: Model selector with `Live` vs `Static` source badge, custom model ID override field, and reasoning effort picker (`low`, `medium`, `high`, `max`).
- **Sessions**: Session sidebar / drawer with search, new session creation, rename, and delete actions.
- **Streaming Conversation View**: Displays messages in turn order. Streams incoming assistant response in real-time from `chat send --ndjson` (`delta` events). Markdown-light rendering with formatted copyable monospace code blocks.
- **Stop Button**: Sends cancellation request (`POST /api/v1/cli/{call_id}/cancel`) to terminate the agent CLI subprocess on the workstation.

#### 7. Settings Screen (`/(tabs)/settings`)
- Server Connection Information: Server Name, Host, Port, Scope (`mobile`), Paired Date.
- Encryption Status: Detailed TLS / VPN status.
- Theme Preference: System Default, Light, Dark (persisted in local preferences).
- Diagnostic Export: Copyable JSON report containing app version, OS platform, connection state, and recent sanitized error messages. All tokens, pairing codes, and message texts are strictly redacted.
- **Unpair Button**: Confirms with user, sends `POST /api/v1/remote/unpair` to workstation, wipes `expo-secure-store`, and redirects to Pair screen.

### 8.4 Network Resilience and Lifecycle

- **Foreground Reconnection**: Listens to React Native `AppState` change events. When returning to `active` from background, automatically triggers a health check ping to resume data streams.
- **Background Suspension**: Polling timers (such as Paper Trading 3s polling) are immediately suspended when the app enters `background` state to preserve battery and network bandwidth.
- **Exponential Backoff**: Transient network disconnects trigger reconnect retries at 1s, 2s, 4s, 8s, up to 30s max interval with randomized jitter.
- **Global Error Banner**: Surfaces persistent connectivity issues (Offline, Server Unreachable, 401 Unauthorized, 403 Forbidden) non-intrusively at the top of the viewport.

---

## 9. Security Model and Threat Analysis

| Threat | Attack Vector | Mitigation in VectorTrading Remote Architecture |
|---|---|---|
| **Stolen Device Token** | Adversary extracts token from phone storage or memory. | 1. Token is stored exclusively in OS hardware keystore (`expo-secure-store`).<br>2. Workstation user can revoke any device instantly via `pbt remote revoke <device_id>` or `--all`.<br>3. Token is confined to `mobile` scope allow-list (cannot modify alphas, delete data, or launch backtests). |
| **Plain LAN Sniffing** | Attacker captures unencrypted HTTP traffic on shared Wi-Fi. | 1. Remote mode defaults to private mesh VPNs (Tailscale / WireGuard) where traffic is end-to-end encrypted.<br>2. On plain LANs, UI displays prominent warning badge ("Plain LAN - Not Encrypted").<br>3. Optional self-signed TLS (`pbt serve --remote --tls`) with fingerprint pinning (`fp=`) blocks interception. |
| **Pairing Code Brute Force** | Attacker on LAN guesses the 8-character pairing code. | 1. 8 characters of Crockford base32 provides 32^8 ≈ 1.099 × 10^12 entropy.<br>2. Short TTL (default 300s) limits the window of opportunity.<br>3. Strict rate limiting: 5 failed attempts per minute from an IP locks the IP for 60 seconds (`PAIR_RATE_LIMITED`). |
| **Malicious Paired Phone** | Compromised phone attempts arbitrary code execution or data deletion. | 1. Gateway resolves commands strictly against `REGISTRY` AST; arbitrary shell commands cannot be executed.<br>2. Global options `--home` and `--db` are rejected, preventing traversal outside workspace.<br>3. All path-valued arguments are blocked.<br>4. Agent harness config editing (`chat harnesses set`) is forbidden, blocking `extra_args` injection. |
| **Replay Attacks** | Eavesdropper replays captured pairing or unpairing requests. | 1. Pairing codes are single-use and consumed atomically in SQLite (`used = 1`).<br>2. Transport is encrypted via VPN or TLS, preventing packet capture in transit. |

---

## 10. Testing and Verification Strategy

Verification does not require physical mobile devices, Android SDK, or Xcode on the build machine.

```
 +-------------------------------------------------------------------------+
 |                            Test Verification                            |
 |                                                                         |
 |  [Python Core & Gateway]       [Mobile TypeScript & UI]    [End-to-End] |
 |  • pytest tests/server/        • tsc --noEmit             • scripts/    |
 |  • pytest tests/cli/           • npm run lint               mobile_e2e  |
 |  • Table tests for scopes      • jest (mock transport)     (loopback    |
 |  • ruff check & mypy strict    • expo export (iOS & Android) integration)|
 +-------------------------------------------------------------------------+
```

### 10.1 Python Server & CLI Tests

- `tests/services/test_remote_store.py`: SQLite store operations, pair code creation and expiry, atomic consumption, device registration, SHA-256 token hashing, `hmac.compare_digest` timing safety.
- `tests/services/test_remote_pairing.py`: Crockford base32 generator, TTL expiry calculation, in-memory IP rate limiter (5 fails/min -> 429 lockout).
- `tests/services/test_remote_scopes.py`: Table-driven test evaluating every registered command in `vector_trading.cli.runner.REGISTRY`: asserts permitted commands succeed and prohibited commands raise 403 `FORBIDDEN_COMMAND`. Asserts rejection of `--home`, `--db`, path options, and abbreviations.
- `tests/server/test_remote_auth.py`: FastAPI `TestClient` tests: unauthenticated requests to `/api/v1/*` return 401 `UNAUTHORIZED`, valid Bearer token passes, reduced `/healthz` payload in remote mode, standard non-remote mode is unchanged.
- `tests/server/test_remote_audit.py`: Verifies audit log emission, validates JSON Lines structure, and asserts that prompt text and tokens are never written.
- `tests/cli/test_remote_cmd.py`: CLI tests for `pbt remote pair`, `pbt remote devices`, `pbt remote revoke`, `pbt remote status` in text and `--json` modes. Tests address policy validation logic with mock IP addresses.

### 10.2 Mobile Application Tests

- **Type Safety**: `npm run typecheck` (`tsc --noEmit`) under `apps/mobile/` with strict mode.
- **Unit & Component Tests**: `npm run test` using Jest and `@testing-library/react-native`:
  - `ConnectionStore`: Token saving, loading, clearing with mocked secure store.
  - `HttpTransport`: Request header injection, NDJSON streaming parser across fragmented chunks, timeout handling, error mapping.
  - `ChartMath`: Geometry calculations, point downsampling, and touch-scrub coordinate mapping.
  - `PaperPolling`: Verifies 3-second polling interval and timer cleanup on unmount/background.
  - `Diagnostics`: Grep test verifying diagnostic payload contains no tokens or user prompts.
- **Bundle Verification**:
  - `npx expo export --platform android`
  - `npx expo export --platform ios`
  Both bundle commands must build JavaScript bundles without errors, proving syntax and dependency validity for both mobile operating systems.

### 10.3 End-to-End Integration Test

A dedicated integration runner (`scripts/mobile_e2e.py` and `apps/mobile/e2e/runner.ts`):
1. Starts real `pbt serve --remote --host 127.0.0.1 --port <p>` with temporary home directory.
2. Invokes `pbt remote pair --json` to generate pairing code.
3. Node client executes pairing handshake `POST /api/v1/remote/pair`.
4. Executes `GET /api/v1/remote/me` with Bearer token.
5. Executes `runs list` through `POST /api/v1/cli`.
6. Executes streamed `chat send --ndjson` turn with mock harness executable.
7. Executes prohibited command (`backtest`) and asserts HTTP 403 `FORBIDDEN_COMMAND`.
8. Invokes `pbt remote revoke` on PC and asserts subsequent call receives HTTP 401 `UNAUTHORIZED`.
9. Terminates server cleanly and removes temporary files.

---

## 11. Implementation Checklist and Task Board Mapping

### 11.1 Subsystem Checklist (Issues #47 through #57)

- [x] **MOB-01** [Spec 30]: Architecture specification, decisions M-1..M-9, contracts, scope tables, and checklists. (Issue #47)
- [ ] **MOB-02** [Server Core]: SQLite device store, pairing code generator, Bearer auth middleware, `mobile` scope allow-list, audit logger. (Issue #48)
- [ ] **MOB-03** [App Scaffold]: Expo project setup, TypeScript strict, `ConnectionStore`, authenticated `HttpTransport`, tab navigation shell. (Issue #49)
- [ ] **MOB-04** [CLI Remote]: `pbt remote pair`, `devices`, `revoke`, `status` commands; `pbt serve --remote` flag, address policy, `server.json`. (Issue #50)
- [ ] **MOB-05** [QR & Deep Link]: Camera QR scanner (`expo-camera`), `vtpair://` deep link parser (`expo-linking`), pairing confirmation modal. (Issue #51)
- [ ] **MOB-06** [Runs Screen]: Filterable run catalog, run detail metrics, SVG equity and drawdown curves with touch-scrub, trade pagination. (Issue #52)
- [ ] **MOB-07** [Alphas & Datasets]: Read-only alpha catalog, monospace source code viewer, dataset schema preview and summary stats. (Issue #52)
- [ ] **MOB-08** [Paper Trading]: Live status card, positions and orders tables, 3s foreground polling, pause/resume/stop confirmation dialogs. (Issue #53)
- [ ] **MOB-09** [Agent Chat]: Harness picker, model and reasoning pickers, session management, streaming NDJSON text deltas, Stop button. (Issue #54)
- [ ] **MOB-10** [Settings & Network]: Server metadata, theme switcher, redacted diagnostics export, foreground reconnect, unpair workflow. (Issue #55)
- [ ] **MOB-11** [TLS & Pinning]: Workstation self-signed TLS generation, fingerprint in `vtpair://` link, client certificate fingerprint verification. (Issue #56)
- [ ] **MOB-12** [E2E & Release]: `scripts/mobile_e2e.py` integration suite, `mobile-release.yml` EAS build workflow, documentation in main README. (Issue #57)

### 11.2 Screen Checklist

- [ ] **MOB-S01** [Screen: Pair]: QR camera scanner, manual input fallback, deep link handler, network encryption badge.
- [ ] **MOB-S02** [Screen: Home]: Server health badge, paper trading summary card, quick links to recent backtests.
- [ ] **MOB-S03** [Screen: Runs]: Filterable list, metrics grid, interactive SVG equity/drawdown curves, trade table pagination, run compare.
- [ ] **MOB-S04** [Screen: Alphas]: Alpha catalog list, metadata overview, monospace source code inspection view.
- [ ] **MOB-S05** [Screen: Datasets]: Dataset catalog, schema preview table, summary statistics.
- [ ] **MOB-S06** [Screen: Paper]: Portfolio equity summary, positions and orders tables, 3s poll, confirmed execution controls.
- [ ] **MOB-S07** [Screen: Chat]: Harness selection, model/reasoning selection, session list with search, streaming response view, cancel control.
- [ ] **MOB-S08** [Screen: Settings]: Connection parameters, network security badge, theme selector, copyable redacted diagnostics, unpair action.

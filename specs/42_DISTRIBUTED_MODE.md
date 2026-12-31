# Spec 42: Distributed Mode: One Main, Compute Workers and Remotes

| | |
|---|---|
| **Status** | Ready, built (DIST-01 to DIST-08). This spec is the addendum of [Spec 30](30_MOBILE_REMOTE.md) and [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 3 for distributed mode; where Spec 30 and this spec differ, this spec holds. |
| **Decisions** | [D-140](24_DECISIONS_AND_OPEN_QUESTIONS.md) (one main, compute workers, remotes), [D-144](24_DECISIONS_AND_OPEN_QUESTIONS.md) (a bot's command on a worker that accepts commands), [D-75](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the phone as a remote), [D-71](24_DECISIONS_AND_OPEN_QUESTIONS.md) (the gateway) |
| **Code** | `vector_trading/services/remote/` (`store.py`, `nodes.py`, `node_client.py`, `scopes_nodes.py`, `scopes_refused.py`), `vector_trading/services/dispatch/`, `vector_trading/services/job_registry.py`, `vector_trading/server/remote.py`, `remote_access.py`, `laptop_page.py`, `remote_nodes.py`, `node_routes.py`, `vector_trading/cli/commands/remote.py`, `nodes.py`, `jobs.py`, `dispatch_on.py`, `serve.py`, `apps/desktop/src-tauri/src/remote/`, `web/src/screens/workers/`, `web/src/screens/devices/` |
| **Operator guide** | [`docs/distributed_mode.md`](../docs/distributed_mode.md): add a worker, pair a laptop or the desktop app, recover a lost worker |
| **Related** | [26 Server](26_PYTHON_API_AND_VITE_UI.md) section 4.7 (the guard), [33 Live connectors](33_LIVE_CONNECTORS.md), [14 Data](14_DATA_LOADING_AND_INGESTION.md) section 5 (the `vt1:` fingerprint) |

---

## 1. Roles

Three roles, and each talks only to the main.

| Role | How many | Runs | Holds |
|---|---|---|---|
| **Main** | exactly one | `vth serve` (local mode) and `vth serve --remote` on one home | the run store `data/vt.sqlite`, the job registry `data/jobs.sqlite3`, accounts and their keys, live trading, schedules, paper sessions, alerts, the device store `remote/remote.sqlite3`, the audit log, the datasets the workers use |
| **Compute worker** | zero or more | `vth serve --node` on its own home, on the same or another machine | its own store, the jobs a main sent it and their results until the main takes them; no connectors key, no account file, no `VT_CONNECTORS_KEY`, no scheduler |
| **Remote** | any | a phone (scope `mobile`), a laptop's browser or the desktop app (scope `operator`) | one revocable device token for the main |

- The main dials its workers; a worker never dials the main, another worker or a remote.
- A remote pairs with the main only. Pairing, revoking and every key stay at the main's own
  console; no remote can make a code, list the codes or revoke a device.
- Live trading, accounts, keys, schedules and paper sessions run on the main only. No command
  places them on a worker (Spec 28 section 3.3, allow-list). One exception, D-144: the main still
  keeps and fires every schedule, but the program of a `command` schedule that uses no secret may
  run on one worker whose owner started it with `--accept-commands` (section 4.1). An agent turn
  never does.
- Nothing fails over. When the main is away, remotes can do nothing and workers finish what runs
  and keep the results in their spool (Spec 28 section 3.4).

## 2. Decisions

[D-140](24_DECISIONS_AND_OPEN_QUESTIONS.md) is the record, with reasons and the rejected designs.
In short:

1. One main, no failover in version 1.
2. Live trading, accounts, keys, schedules and paper stay on the main.
3. The main dials the workers and imports their results; workers never reach other workers or
   remotes.
4. Each worker keeps its own store; no database is shared.
5. The main is the source of the datasets: before a job, it sends a worker the datasets it lacks,
   checked by their `vt1:` fingerprint.
6. "Worker" is the word in the UI; `vth nodes` is the command group (the word "worker" already
   names the desktop app's `vth worker --stdio`, a bot role, a JS plugin runtime and a data cache
   process).
7. A laptop or the desktop app has the scope `operator`: backtests, optimizations, downloads,
   paper control, schedules and `connectors halt`; no live run, no key, no device management.
8. A compute worker never runs a download whose source needs a login: those stay on the main.
9. The desktop app is a remote of a main in version 1; it never hosts a main.
10. A command schedule may name one worker that accepts commands
    ([D-144](24_DECISIONS_AND_OPEN_QUESTIONS.md), section 4.1). It is never moved to another node
    and never retried.

## 3. Addendum to Spec 30

### 3.1 Platforms and scopes (replaces the `CHECK`s of Spec 30 section 3.8)

`remote.sqlite3` is created at version 1 as Spec 30 section 3.8 writes it and migrated at once to
version 2 (`PRAGMA user_version = 2`). SQLite cannot change a `CHECK`, so `devices` is copied into a
new table:

- `devices.platform` is one of `ios`, `android`, `laptop`, `desktop`, `worker`;
- `devices.scope` is one of `mobile`, `operator`, `worker`; `devices.node_id` is new (the node id
  of a main that paired with this home as a worker);
- `pair_codes.scope` (default `mobile`) is the scope a code grants;
- `nodes` holds the workers a main added (Spec 28 section 3.2).

A code redeems only for a platform of its own scope:

| Platform | Scope | Code made by | Where the client redeems it |
|---|---|---|---|
| `ios`, `android` | `mobile` | `vth remote pair` (or the banner of `vth serve --remote`) | `POST /api/v1/remote/pair` |
| `laptop` | `operator` | `vth remote pair --scope operator` | `POST /pair/laptop` (section 3.3) |
| `desktop` | `operator` | `vth remote pair --scope operator` | `POST /api/v1/remote/pair` (section 3.4) |
| `worker` | `worker` | `vth nodes pair-code` at the worker | `POST /api/v1/remote/pair` from the main (`vth nodes add`) |

The rest of Spec 30 sections 3.4 to 3.11 holds for every platform: an 8-character code, single
use, 60 to 900 s, a new code ends the earlier unused ones, the same rate limit, a 43-character
token stored as its SHA-256, 90 days idle revokes, one audit line per request.

### 3.2 `vth remote pair --scope` (amends Spec 30 section 5.6)

**`vth remote pair [--ttl SECONDS] [--label TEXT] [--host ADDR] [--port N] [--scope mobile|operator]`**
(`vt.remote.pair.v2`, the schema is unchanged)

- `--scope` default `mobile` (a phone). `operator` makes a code for a laptop's browser or the
  desktop app. Any other value: "--scope must be mobile or operator". A worker's code comes from
  `vth nodes pair-code`, never from `remote pair`.
- With `--scope operator`, `link` is the server's root, `<scheme>://<host>:<port>/`, and not the
  pair page: a laptop opens it and the sign-in page asks for the code. The text ends with
  `On the laptop: open the link in a browser and type the code.`
- `--ttl` is 60 to 900 for every scope (`check_code_ttl`, `MAX_CODE_TTL = 900`).

### 3.3 A laptop: the web UI in remote mode (amends Spec 30 sections 3.2 and 3.9)

`vth serve --remote` serves the built web UI to devices of scope `operator`, and to no other
scope; `vth serve --node` serves none. Code: `server/remote_access.py`, `server/laptop_page.py`.

| Method | Path | Auth | Handler |
|---|---|---|---|
| `POST` | `/pair/laptop` | none, rate limited (Spec 30 section 3.5) | the sign-in form: an `operator` code for a cookie |
| `GET`, `HEAD` | any other path outside `/api/`, not `/healthz` | token of scope `operator` | the web UI and its files |

- **Sign-in page.** A browser (it accepts `text/html`) that loads a page of the UI with no valid
  token gets 401 with the sign-in page: the code and a name for the laptop. Any other client keeps
  the JSON error body of Spec 30 section 3.3.
- **`POST /pair/laptop`.** An urlencoded form of at most 4096 bytes with one `code` and one
  `device_name` (1 to 64 characters, no control character). The rate limit, the single-use code
  and the `pair` audit line are those of `POST /api/v1/remote/pair`. A good code makes a device of
  platform `laptop` and answers 303 to `/` with the cookie; the token is in no body and no URL. A
  wrong, used or expired code answers 401 with the page and "the pairing code is wrong, used or
  expired; make a new one on the main with: vth remote pair --scope operator".
- **The cookie.** `vth_operator=<token>; Path=/; Max-Age=7776000; HttpOnly; SameSite=Strict`, plus
  `Secure` on a TLS server. It counts only for a device of scope `operator`: a phone's token in the
  cookie is refused. An `Authorization` header, when there is one, decides alone. Two
  `vth_operator` cookies count as none.
- **Calls of `/api/`.** On the cookie a call must also carry `X-Requested-By` (any value), which a
  form or a link of another site cannot add; without it the answer is 403 `CROSS_SITE_REQUEST`. The
  web transport sends it with every call; a 401 reloads to the sign-in page.
- **Commands.** The gateway checks every command against the `operator` scope (Spec 28 section
  3.2). It has `jobs places`, `alphas setup`, `data list --all` and `metrics list`, so Run on works
  on the Setup, Optimize and Download forms as at the main; a phone has none of the four. The guard
  of Spec 26 section 4.7 still answers first; its remote-mode message is now "remote mode takes no
  requests from pages of other sites, only from its own web UI".
- **Websockets** are closed (code 1008) in remote mode.
- **Banner.** Without `--node`, the banner of Spec 30 section 5.4 ends with
  `  laptop: open the address above in a browser and type a code from: vth remote pair --scope operator`.
- `vth serve --host <address> --allow-remote` still serves every command with no login; it now
  warns so and names `vth remote pair --scope operator` for a laptop.

### 3.4 The desktop app as a remote

The desktop app runs `vth` on its own computer, or, once paired, sends every command of its
allow-list to one main's `POST /api/v1/cli` with `Authorization: Bearer <token>`, as platform
`desktop`, scope `operator`. Code: `apps/desktop/src-tauri/src/remote/`.

- The person pairs it from Devices, This app as a remote, with the main's address, its certificate
  fingerprint (from `vth remote status`) and a code from `vth remote pair --scope operator`. The
  app posts `POST /api/v1/remote/pair` with `platform: "desktop"`.
- `https` trusts only the leaf certificate whose SHA-256 is the pinned fingerprint, inside its
  validity dates; plain `http` is taken for this computer's loopback only.
- The token is kept in `remote.json` in the app's config folder (mode 0600 on Unix), is never sent
  to the page or logged, and is only ever sent to that main. Unpair forgets it.
- The app never hosts a main: it starts no server.

### 3.5 A worker in remote mode (amends Spec 30 sections 5.1 and 5.4)

`vth serve --node` is remote mode with the node routes `/api/v1/node/*`, which only a device of
scope `worker` reaches. It starts no scheduler, makes no phone code (`--pair` is refused: "--pair
makes a phone's code; at a worker run: vth nodes pair-code") and refuses a home that holds venue
credentials or bot secrets, naming which. `--accept-commands` (only with `--node`; an inherited
`VT_NODE_COMMANDS` counts for nothing) also lets it run bot commands (section 4.1); the banner then
adds a line that starts with `  commands   ACCEPTED`. Its banner adds
`  worker     runs backtest, optimize and data download for its paired main; pair it with: vth nodes pair-code`.
Pairing, scopes, dispatch, readiness and failure handling are Spec 28 sections 3.2 to 3.4.

### 3.6 What does not change

The `mobile` scope (Spec 30 section 4) is unchanged; the `jobs` and `nodes` commands are refused to
it. The phone app, its pairing link `vtpair://` and its pinning are unchanged. Detached chat calls
(Spec 30 section 11) are unchanged.

## 4. Addendum to Spec 28

Spec 28 sections 3.1 to 3.4 are the contract of the job registry, node pairing, dispatch and
failure handling; this section adds only what spans them.

- **Remote mode allows the scope of the device.** A request of `vth serve --remote` runs under the
  scope its token was paired with: `mobile`, `operator` or `worker`. Remote mode mounts the web UI
  for `operator` devices only (section 3.3); `vth serve --node` mounts none.
- **The command surface.** `vth nodes` (`pair-code`, `add`, `list`, `status`, `revoke`, `ready`),
  `vth jobs` (`list`, `places`, `show`, `cancel`, `retry`, `import`) and `--on WORKER|auto|main` on
  `backtest`, `optimize` and `data download` (and on `jobs retry`). Without `--on` nothing is placed
  on a worker.
- **The web UI.** Workers (`/workers`, `/workers/add`, `/workers/:id`), Jobs (`/jobs`,
  `/jobs/:id`) and Run on (the `--on` choice, from `jobs places`) on the Setup, Optimize and
  Download forms, all on the same commands; Devices pairs a laptop, a phone or the desktop app.

### 4.1 A bot's command on a worker (FINAL-09, D-144)

A `command` schedule ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) sections 7.2 and 8.12) has
`on`: `main` (the default) or the node id of one worker. Code: `services/dispatch/command_spec.py`
(the spec and both checks), `command_run.py` (the main), `command_job.py` (the worker's process).

**Who opts in.** The worker's owner types `vth serve --node --accept-commands` at the worker.
Without it `accepts` of `nodes ready` does not list `bots command`, and the worker refuses such a job
itself (403 `COMMANDS_REFUSED`) whatever the main sends. With it, a main paired with the worker may
run any program on the worker's `PATH`, with files it sends, as the operating system user that
serves the worker. There is no sandbox: start such a worker only for a main you trust, as a user that
may do no more than its jobs need.

**What stays on the main**, refused by `bots schedules add|edit --on` (`SCHEDULE_INVALID` reason
`on`) and again before every run (the command may have been registered anew): a command with
`secret_env`, `secret_out` or `cwd`; one whose declared `env` names look like a credential (`KEY`,
`SECRET`, `TOKEN`, `PASSW`, `AUTH`, `SESSION` and the like in the name) or start with `VT_`, `LD_` or
`DYLD_`; one with an argument or a declared value that looks like a credential (the secret rule of
Spec 31, or a login in a URL); one with a pinned file over 1 MiB, or with two pinned files of one
name. The checks read names and values: a credential a person wrote into the text of a pinned script
cannot be recognized and would travel with the script.

**Job spec**, a closed object; the worker checks it again (`rules.check_spec`, 422 `REFUSED`):

| Field | Rule |
|---|---|
| `kind` | `bots command` |
| `bot_id`, `command_id`, `run_id` | the ids of the bot, its command and the schedule run |
| `program` | a file name, never a path: the worker finds it on its own `PATH` |
| `args` | at most 64 texts of 4 096 characters; the path of a pinned file, alone or after `=`, travels as the file's name |
| `files` | at most 16 of `{name, sha256, content}` (base64, at most 1 MiB each); a name has no separator and no leading `.` or `-`, and no two differ only in case; the content must match its hash |
| `env` | at most 16 names with values; never a name the worker sets itself (`PATH`, `HOME`, ...), `VT_*`, `LD_*`, `DYLD_*` or a name that looks like a credential |
| `timeout_s` | 1 to 21 600 (6 h); a registered command has at most 14 400 |

The main checks the pin (`COMMAND_CHANGED`) and then reads each file once and checks those bytes
against the pin, before a job row is made or anything is sent.

**At the worker.** The files go to `<spool>/work/` (0700, files 0600). `job_child` starts the program
with no shell, in that folder, in its own process group, with standard input closed. Its environment
is built from nothing: the allow list of Spec 32 section 8.11 as the worker has it, the names of
`env`, `VT_BOT_ID` and `VT_RUN_ID`. The memory limit is that of every job (4096 MiB a process,
Linux) and the program cannot raise it. The whole group is stopped on the timeout, on a cancel and
when the worker that started it is gone; what is left of it is killed when the program ends or when
the job's process is killed. The worker logs nothing of the output.

**Result bundle.** `manifest.json` (`kind` `command`, `bot_id`, `command_id`, `run_id`) and
`command.json` (`status`, `exit_code`, `error`, `log`: the last 1 MiB of output, `cut`,
`duration_ms`). The main refuses a bundle that names another bot, command or run than its job row
(`IMPORT_REFUSED`). The job is `failed` at the main when the command failed.

**Placement and failure.**

| What happens | The run |
|---|---|
| the worker is not ready, does not accept commands, does not answer, is busy or refuses the job | `skipped`, reason `placement`, the worker's reason in `error` (`PLACEMENT_REFUSED`); no other node takes it |
| a pinned file or the definition changed | `failed`, `COMMAND_CHANGED`; no job |
| the send got no answer and the worker cannot say it has no such job | `failed`, `LOST` |
| the worker is silent for 90 s and a stop request fails, or it was revoked, or it has no record of a job it took | `failed`, `LOST`; the program may still run there; no retry |
| the main stops while the program runs | stays `running` with its `job_id`; the program goes on, and `vth serve` takes the result when it is back (Spec 28 section 3.4). Until then the bot's next run asks once and is `skipped` with reason `overlap` if it still runs |
| the bot was deleted meanwhile | the result is taken and dropped; a new bot of that id never gets it |

`jobs retry` refuses a `bots command` job: a command may have effects.

## 5. Outbound data

- The main dials only the worker addresses a person added with `vth nodes add` (`https` pinned by
  fingerprint, plain `http` to loopback only, proxy variables ignored). Datasets and results travel
  on that link.
- A laptop's browser and the desktop app talk only to the main they paired with.
- A command schedule placed on a worker sends that worker its pinned files, arguments and declared
  environment values (section 4.1), on the same link and to no other host.
- A worker downloads from the same public sources the main would; it holds no credential.
- No third-party host is added by distributed mode.

## 6. Limits of version 1

- One job at a time per worker (`BUSY`); a job has 4096 MiB of data and 6 h.
- The spool keeps a result for 7 days or until the main takes it; 32 results or 4 GiB fill it.
- A worker whose address or certificate changes must be revoked and added again
  ([`docs/distributed_mode.md`](../docs/distributed_mode.md)); its unclaimed results stay with the
  old pairing.
- Plugins on a worker are installed by a person at the worker's own console.
- No failover, no leader election, no second main.

## 7. Tests

`tests/python/test_remote_store.py`, `test_remote_scopes.py`, `tests/api/test_remote_pair.py`,
`test_remote_laptop.py`, `test_remote_origin.py`, `tests/cli/test_remote_cmd.py`,
`tests/cli/test_nodes.py`, `tests/cli/test_jobs.py`, `tests/services/test_job_registry.py`,
`test_dispatch_rules.py`, `test_dispatch_node.py`, `test_dispatch_loopback.py`,
`test_dispatch_import.py`, `test_dispatch_failure.py`, `test_dispatch_command.py`, `test_readiness.py`; the browser tests
`web/e2e/remote-laptop.spec.ts`, `workers.spec.ts`, `workers-offline.spec.ts`, `devices.spec.ts`;
the desktop app's `cargo test --lib remote` in `apps/desktop/src-tauri`.

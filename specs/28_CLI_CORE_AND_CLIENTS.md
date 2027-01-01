# Spec 28: The CLI as the Core Interface, and its Clients

| | |
|---|---|
| **Status** | Ready. Living checklist: tick a box in the change that completes it. |
| **Decisions** | D-69 (the CLI is the one interface), D-70 (plain text by default), D-71 (the gateway), D-72 (client technology), D-73 (risk and paper trading) in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| **Supersedes** | D-52 (the web UI no longer has a private API), the Markdown default of D-36, and [Spec 16](16_WEB_UI.md) |
| **Related** | [13 CLI](13_CLI.md), [26 Python API and Vite UI](26_PYTHON_API_AND_VITE_UI.md), [15 Paper trading](15_PAPER_TRADING.md), [17 Terminal UI](17_TERMINAL_UI.md), [09 Risk](09_RISK_AND_WEIGHT_PIPELINE.md) |

---

## 1. Shape

```
        +-----------+     +-----------+     +------------------+
        | terminal  |     |  web UI   |     |   desktop app    |
        | UI (TUI)  |     | Vite/React|     | Tauri + same UI  |
        +-----+-----+     +-----+-----+     +--------+---------+
              |                 | HTTP             | spawn or HTTP
      spawn   |           +-----v-----+            |
      `vth`   |           |  gateway  |<-----------+
              |           | `vth serve`|
              |           +-----+-----+
              |                 | in-process call of the same runner
        +-----v-----------------v-------------------------------+
        |  CLI  `vth`   text by default, --json, --ndjson         |
        +----------------------------+--------------------------+
                                     |
        +----------------------------v--------------------------+
        |  core: `vector_trading.services` (Python) over the      |
        |  Rust crates vt-core, vt-frame, vt-io (via _core)       |
        +---------------------------------------------------------+
```

1. **The CLI is the only public interface of the core.** Every feature is a command. A client
   never imports `services`, never reads the store files and never has a private route.
2. **Three clients**: a terminal UI, a web UI and a desktop app. Each one only runs `vth` commands
   and reads their output.
3. **The gateway** (`vth serve`) is a transport, not an API: it runs the same command runner in a
   warm process so a browser (which cannot start a process) and an editor (which needs answers in
   milliseconds) can call commands. Its one data route is `POST /api/v1/cli`.
4. A feature exists when its command exists. A client feature is done when it only uses commands.

## 2. Output contract (every command)

| Mode | Option | stdout | Use |
|---|---|---|---|
| Text | default | Plain text: aligned tables, `key  value` blocks, no colour codes, no Markdown syntax | People, shell, agents |
| JSON | `--json` | Exactly one envelope (below) | Programs and clients |
| Events | `--ndjson` | One JSON event per line, ending with `result` or `error` | Long commands, progress |

- stderr carries progress bars (terminal only), notices and the text form of errors. stdout never
  carries anything else.
- Envelope: `{"ok": true, "schema": "vt.<name>.v1", "data": {...}}` or
  `{"ok": false, "schema": "vt.error.v1", "error": {"code", "message", "details"}}`
  ([Spec 13](13_CLI.md) section 3.3). Exit codes and error codes follow section 3.4 of that spec.
- Events follow [Spec 13](13_CLI.md) section 3.5: `start`, `progress` (`percent` never decreases),
  `notice`, `bar`/`quote` for live feeds, `result`, `error`, `cancelled`.
- Every command accepts `--json` and `--ndjson` after its name, and `--home DIR` (also
  `VT_HOME`) before or after it. `Ctrl-C` and `SIGTERM` cancel and exit 4.
- Text errors: `Error [CODE]: message` on stderr, then one `  - field: message` line for each of
  `details.problems`; the message says what to do. The terminal UI adds a `Fix:` line
  ([docs/cli/01_conventions.md](../docs/cli/01_conventions.md) section 5.1).
- A command that cannot stream rejects `--ndjson` with a usage error.

## 3. The gateway

| Route | Body | Result |
|---|---|---|
| `POST /api/v1/cli` | `{"argv": ["backtest", "--alpha", "x"], "stdin": null}` | The `--json` envelope, HTTP 200 (a failed command is still 200 with `ok: false`; HTTP errors mean the transport failed) |
| `POST /api/v1/cli/stream` | same | NDJSON events; the first event is `{"event": "start", "call_id": "..."}` |
| `POST /api/v1/cli/{call_id}/cancel` | - | Cancels a streaming call |
| `GET /healthz`, `GET /api/v1/cli/commands` (the command list) | - | Liveness and versions |

- Only commands marked **G** in section 4 are callable through the gateway. `serve`, `ui` and
  `tui` are not.
- The gateway binds `127.0.0.1` unless `--allow-remote` is given, adds no login (D-56) and
  refuses a foreign Host or Origin and cross-site reads
  ([Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 4.7).
- Exception: `vth serve --remote` ([Spec 30](30_MOBILE_REMOTE.md), D-75) binds a VPN or LAN
  address, requires a device token on every route but `/healthz`, pairing and the export and OAuth
  discovery paths ([Spec 38](38_LIVE_EXPORT.md) section 8: an export key stands there, and the
  discovery paths answer 404), allows the commands of the scope the device was paired with
  (`mobile`, `operator` or `worker`, section 3.2), mounts the web UI for `operator` devices only
  (none under `--node`) and never the old REST routes ([Spec 42](42_DISTRIBUTED_MODE.md) section
  3.3).
- Static files of the web UI are served from the same port.
- The old REST routes of [Spec 26](26_PYTHON_API_AND_VITE_UI.md) stay until every web page is
  migrated (section 6), are marked deprecated in the OpenAPI document and are then deleted.

### 3.1 Job registry (distributed mode, DIST-01)

The main keeps a durable row per gateway job in `<data>/jobs.sqlite3` (table `jobs`), apart from
`vt.sqlite`: opening it marks nothing as interrupted. Code: `services/job_registry.py`,
`services/job_events.py`, `server/routes/cli_jobs.py`.

- **Which calls.** Every `POST /api/v1/cli/stream` call, and every `POST /api/v1/cli` call that
  carries `request_id`. Plain calls without one (the many reads a page makes) write no row. The
  `jobs` commands themselves write none.
- **Row.** `id` (`jb_` and 12 hex), `request_id`, `caller` (`local` or `device:<id>`), `origin`,
  `command` (the command path), `argv` and `stdin` (local calls only), `kind` (`call` or
  `stream`), `target` (`main`), `worker_id`, `placement` (the reason, `main: gateway call` until
  dispatch exists), `state` (`queued`, `placed`, `running`, `succeeded`, `failed`, `lost`,
  `cancelled`), `attempts`, `retry_of`, `durable`, `created`, `started`, `finished`, `heartbeat`,
  the owner (`owner_pid`, `owner_id`), `cancel_requested`, the error code and message, the kept
  envelope (at most 1 MiB, local calls only), `result_ref` (the `run_id` or `id` of the result) and
  the number of events. The newest 2000 finished rows are kept.
- **Remote calls** keep only the command path, the state and the times: never the argv, the
  standard input, the envelope or the error message ([Spec 30](30_MOBILE_REMOTE.md) section 3.11).
  Their envelope is kept in memory (64 jobs) for a replay of their request id.
- **Standard input** is kept (at most 1 MiB) only for a local call of a retryable command:
  `connectors add --fields-file -` reads secrets from it, so no other row keeps it.
- **Request id.** `request_id` (8 to 128 of `A-Z a-z 0-9 . _ : -`) is unique per caller. The same
  id again replays the first job: `/cli` waits while it runs and returns its envelope; `/cli/stream`
  answers with the first job's events, as an attach does, with `"replayed": true` in the
  `attached` line. The command never runs twice. The same id with another command (or, locally,
  other arguments) is `REQUEST_ID_REUSED` (an envelope for `/cli`, HTTP 409 for `/cli/stream`).
- **Heartbeat and lost.** The process that runs a job writes its heartbeat every 10 s and passes
  on a cancel asked by another process within 1 s. A reader that finds a running job whose
  heartbeat is older than 30 s settles it `lost` when the owner process is gone, and else shows
  `health: unverifiable`: a silent owner is never taken as stopped.
- **Durable jobs.** In normal mode `/cli/stream` takes `"durable": true`: the job keeps running
  when the client goes away, its events carry `seq` from 1 and go to `<data>/jobs/<id>.ndjson`
  (4096 events or 2 MiB, then only the final event; a reader sees a `gap`). The first event names
  the job: `{"event": "start", "call_id": ..., "job_id": "jb_..."}`, in normal mode for every job.
  `{"attach": "jb_...", "after": N}` replays from that file and follows the job to its end (it
  works from any process and after the client was gone): an `attached` line (`job_id`,
  `command`, `running`), then the events after `N`, then the final event; a job with no event file
  gives its kept envelope. An unknown job is 404 `JOB_NOT_FOUND`. In remote mode `durable` is a
  422 `ConfigError` and `attach` takes only the call ids of section 11 of Spec 30, which is
  unchanged.
- **Commands.** `jobs list` (`--state`, `--command`, `--limit` 1..500), `jobs show ID`
  (`--result` adds the kept envelope), `jobs cancel ID` (asks the job to stop; a job whose owner is
  gone is `lost`; `--mark-lost`, section 3.4), `jobs retry ID` (a `failed`, `cancelled` or `lost`
  job of `backtest`, `compare`, `check`, `optimize` or `data download`, from a local call, runs
  again in this process as a new job with `retry_of` and `attempts + 1`; `--on WORKER|auto|main`
  places a dispatchable one again, section 3.4; no command that can touch an account is retried),
  `jobs import ID` (section 3.4).

### 3.2 Workers: node identity, pairing and scopes (distributed mode, DIST-02)

One main owns accounts, keys, live trading, schedules and paper; compute workers are paired to it
and talk only to it. Decisions: [D-140](24_DECISIONS_AND_OPEN_QUESTIONS.md); the roles, the laptop
and the desktop app as remotes and the addendum of Spec 30: [Spec 42](42_DISTRIBUTED_MODE.md); how an
operator adds a worker and recovers a lost one: [`docs/distributed_mode.md`](../docs/distributed_mode.md). Code: `services/remote/nodes.py`, `node_client.py`, `scopes_nodes.py`,
`scopes_refused.py`, `server/remote_nodes.py`.

- **Identity.** Every home has a node id `n_` and 16 hex (the SHA-256 of its Ed25519 public key)
  and the key `<home>/remote/node_key.pem` (mode 0600), made on first use. A copied home has the
  same id: the main refuses a worker with its own id or the id of another added worker and says to
  remove the key file on the copy.
- **`remote.sqlite3` version 2.** `devices.platform` adds `laptop`, `desktop` and `worker`,
  `devices.scope` adds `operator` and `worker`, `devices.node_id` is new, `pair_codes.scope`
  (default `mobile`) is the scope a code grants, and `nodes` holds the workers a main added (id,
  name, URL, pinned fingerprint, public key, token, device id at the worker, version, protocol,
  added, checked, verified, state, reason, revoked). A code redeems only for a platform of its
  scope (`ios`/`android` → `mobile`, `laptop`/`desktop` → `operator`, `worker` → `worker`).
- **Pairing.** At the worker's console `vth nodes pair-code` (`--ttl` 60..900, needs
  `vth serve --remote`, `--tls` for another machine) prints the code, the address, the certificate
  fingerprint and the line to type at the main: `vth nodes add URL --code CODE --fp FP`. The main
  posts `/api/v1/remote/pair` with `platform: "worker"`, its node id, its `protocol` and a `nonce`;
  the worker answers with the token and `node` (its node id, public key, the signature of the
  nonce, protocol and version), and the main checks the signature against the id. `https` is
  pinned (the certificate's SHA-256 must be the fingerprint, then only that certificate is
  trusted); plain `http` only to a loopback address; proxy variables are ignored. The token is
  kept in `nodes.token` on the main and never printed or logged.
- **Versions.** Node protocol 1 (range 1..1). A main outside the worker's range gets 409
  `VERSION_MISMATCH` before the code is used, with a message naming the side to update; a worker
  outside the main's range is refused the same way by the main.
- **Commands.** `nodes pair-code` and `nodes ready` (this home's report: node id, version,
  protocol and range, `holds_credentials`, `ready` and `reasons`; a home with a connectors key, an
  account file or `VT_CONNECTORS_KEY` (`holds venue credentials`) or with a bot secret, the bot
  secrets key or `VT_BOT_SECRETS_KEY` (`holds bot secrets`) is not ready as a worker) at the
  worker; `nodes add`, `nodes list`, `nodes status [ID]` (asks each worker for `nodes ready`; states `connected`,
  `incompatible`, `revoked`, `unverifiable`: one that does not answer is unverifiable, never
  stopped; `verified` moves only on a good answer), `nodes revoke ID` (unpairs at the worker when
  it answers, `worker_confirmed`; forgets the token; cancels the jobs placed on it that did not
  start) and `nodes ready ID` at the main.
- **Scopes.** `worker`: `version` and `nodes ready` (dispatched jobs use the node routes of
  section 3.3). `operator` (a laptop or desktop): the `mobile` rules, without the rows that set up agents
  (`scopes_agents.AGENT_SETUP`, [D-150](24_DECISIONS_AND_OPEN_QUESTIONS.md): they are the phone's alone), plus `backtest`, `compare`,
  `check`, `optimize`, `alphas setup`, `data download`, `data list` with `--all`, `metrics list`,
  `paper start|status|pause|resume|stop|table`, the `bots schedules` commands a person uses,
  `connectors halt` and `jobs list|places|show|cancel`, each with
  the command's own options but `--home` and the options that name a file on the main, each given
  once but `--param` and `--grid`; never
  `live run`, `exec run`, keys, account setup, pairing, devices, `jobs retry` or `jobs import`.
  The `jobs` and `nodes` commands are refused to the `mobile` scope; bots may read
  `jobs list|places|show`, must ask for `jobs cancel` and `jobs import` and never run `jobs retry` or a
  `nodes` command.
- **Audit.** The worker writes its `pair` line as for a phone (409 `VERSION_MISMATCH` too); the
  main writes `node_add`, `node_cli` and `node_revoke` lines to its own `audit.log` (`device_id` is
  the worker's node id, `client` its host; never the token or the code).

### 3.3 Dispatch, result import and readiness (distributed mode, DIST-04, DIST-05)

The main sends compute jobs to its workers and takes the results back into its own home. Code:
`services/dispatch/` (`rules`, `placement`, `readiness`, `client`, `dispatcher`, `importer`,
`node_server`, `job_child`), `services/data_fingerprint.py`, `server/node_routes.py`,
`cli/commands/dispatch_on.py`.

- **`vth serve --node`.** Remote mode (`--remote`, with `--tls` for another machine) plus the node
  routes `/api/v1/node/*`, which only a device of scope `worker` (a paired main) reaches. It
  starts no scheduler, makes no phone code (`--pair` is refused) and refuses a home that holds a
  connectors key, an account file or `VT_CONNECTORS_KEY`. Banner line `worker`.
- **Allow-list.** `backtest`, `optimize` and `data download`, each named on its own; everything
  else runs on the main only. The argv is rebuilt from the parsed options, less `--json`,
  `--ndjson`, `--quiet`, `--home`, `--on` and the options that name a file or text on the main, a
  saved strategy or the import check (`backtest`: `--source --book --book-json --validate
  --strategy --instruments --unsafe-imports`; `optimize`: `--source --experiment --instruments
  --unsafe-imports`). A value `@FILE` or `-` never travels; `--config --risk --sectors --legs`
  travel as inline JSON only. A download travels only from a core source with no login (`binance
  dnse synthetic tradingview yahoo`); a broker market's dataset (`<market>_<bar>`) downloads on the
  main with its symbol list. The worker checks the same rules again.
- **`--on WORKER` on `backtest`, `optimize`, `data download`.** `WORKER` is a node id or name,
  `auto` or `main`. A named worker wins and is never swapped: when it cannot take the job the call
  is refused with the reason per worker (`details.reasons`). `auto` takes the only ready worker, the
  main when none is ready, and asks to name one when several are. A worker that does not answer is
  `unverifiable`: not checked, so nothing is said to be missing there. Without `--on` nothing is
  placed on a worker. A backtest or optimization on a worker needs `--dataset` and `--alpha` or
  `--combine`.
- **Job.** The main writes a job row (`command`, `argv`, `target` and `worker_id`, `placement`: the
  reason, such as `named by you: box`, `only ready worker: box`, `main: no worker ready (...)`),
  states `queued → placed → running → succeeded | failed | cancelled | lost`. Each answer of the
  worker writes the heartbeat and progress; a worker that stops answering leaves the job `running`
  with health `unverifiable`, and only after 90 s without an answer and a failed stop request is it
  `lost`. `vth jobs cancel` in another process reaches the worker. The result is the command's own
  envelope data plus `dispatch` (`job_id`, `where`, `worker_id`, `placement`, `imported`); text
  ends with `ran on WORKER (PLACEMENT), job ID`.
- **Job spec.** `kind`, `argv`, the alpha files of `--alpha`/`--combine` (flat files of the alphas
  folder, at most 16 of 1 MiB), the datasets read (id, `vt1:` fingerprint, size) and the plugin
  distributions the alpha files import, with versions. Never a credential, a token or a path on
  the main. The fifth kind, `bots command`, is placed by its schedule and never by `--on` of a
  command here; its spec, checks and result are
  [Spec 42](42_DISTRIBUTED_MODE.md) section 4.1.
- **At the worker.** One job at a time (`BUSY`), each in a child process
  (`python -m vector_trading.services.dispatch.job_child`) with the worker's environment less every
  `VT_` variable, `VT_HOME` the worker's home and `VT_ALPHAS_DIR` the job's alpha files, a data
  limit of 4096 MiB (`RLIMIT_DATA`, Linux) and 6 h (SIGTERM, then a kill 10 s later: `TIME_LIMIT`).
  A job belongs to the main that sent it. The spool `<home>/node/spool/<job id>/` keeps the result
  until the main acknowledges it or 7 days pass; while 32 results or 4 GiB wait, a new job is
  refused (507 `SPOOL_FULL`). A job running when the worker stops is `lost` on its next start.
- **Result bundle.** An uncompressed tar: `manifest.json` (`format` 1, `kind`) and either
  `run.json` (the run's rows of `runs`, `run_series`, `run_steps`, `run_artifacts` and its
  `alpha_sources` row; bytes as base64) or `dataset/<file>` with `dataset/meta.json`. The job's own
  process writes it from the store it holds. The main downloads it in pieces of 8 MiB (a cut
  download resumes), checks the SHA-256 and size the worker announced, reads only the expected
  members and writes them into its own store or data folder; it never opens the worker's store.
  A run already imported with the same rows is not imported again (`imported: false`); other rows
  under the same id are refused. A downloaded dataset replaces the main's only when the main's
  fingerprint is still the one it had when the job was placed. Then the main acknowledges and the
  worker frees the spool; a bundle that fails the check is not imported and stays in the spool.
- **Readiness.** `nodes ready` adds `datasets` (id, file, size, `fingerprint`: the `vt1:` hash of
  Spec 14 section 5, from the sidecar when it is current), `plugins` (each installed distribution
  that registers a plugin group: name, version, kind; CCR-28-1: also `display`, `display_name` and
  `tier`, [Spec 41](41_EXTENSION_INTERFACES.md) section 8.6.1, which a job spec does not have), `accepts` (the allow-list under
  `serve --node`, with `bots command` only under `--accept-commands`; else empty) and
  `max_dataset_bytes`. Before placing, the main compares them with
  the spec: a dataset missing or with another fingerprint is sent, unless it is over 4 GiB; a
  plugin missing or at another version refuses the worker with the reason (plugins are installed
  at the worker's own console).
- **Asked before the start.** `jobs places KIND [--alpha NAME] [--dataset ID]`
  (`vt.jobs.places.v1`; KIND `setup`, `optimize` or `download`, whose dataset is the one it writes)
  asks every worker that is not revoked for `nodes ready` and gives `main`, `needs` (`kind`,
  `datasets`, `plugins`, `needs_login`) and `workers`: `id`, `name`, `state`, `reason`, `checked`,
  `ok`, `send`, `reasons`, `load` (`running`, `capacity`), `missing_dataset` (`id`, `fingerprint`,
  `size_bytes`, `sent`: the main sends it when the job starts) and `missing_plugin` (`name`,
  `version`, `has`: the other version found there, or null). The rules are those of `--on`. It
  starts, sends and stores no job. A worker that gives no answer is `checked: false` with `ok` and
  both lacks null: not asked is not missing. A download that may need a login has `needs_login`,
  asks no worker and lists none; a job that cannot travel is refused with the message of its start.
  The answer has no address, certificate, path or anything else a worker holds.
- **Dataset transfer.** `GET /api/v1/node/datasets/ID?sha256&size` gives the bytes already there,
  `PUT ...?sha256&size&offset` adds a piece of at most 8 MiB at exactly that offset, and
  `POST .../commit` keeps the file only when its SHA-256 (of every byte) and size match, moving it
  into the data folder under the dataset's writer lock with its sidecar.
- **Node routes.** `POST /jobs`, `GET /jobs/ID`, `POST /jobs/ID/cancel`,
  `GET /jobs/ID/result?offset&limit`, `DELETE /jobs/ID` and the dataset routes above. Each writes
  one line to the worker's `audit.log`; the main writes `node_job`, `node_cancel`, `node_result`
  and `node_ack` lines to its own. Errors are the Spec 30 error body.
- **Outbound.** The main dials only the worker URLs a person added (`https` pinned, plain `http`
  to loopback only, proxies ignored); datasets and results travel on that link. A worker downloads
  from the same public sources the main would.

### 3.4 Failure handling (distributed mode, DIST-08)

Offline is never proof of stopped. Code: `services/dispatch/recovery.py`, `facts.py`, `retry.py`.
- **Facts.** `jobs list` and `jobs show` give a job placed on a worker a `dispatch` block (else
  `null`): `stop` (`sent`: the worker answered the stop; `stop_unknown`: it did not),
  `unverifiable_since` and `missed` (the worker's answers missed in a row), `result_state`
  (`waiting`: the result waits in the worker's spool; `import_failed`: it failed its hash check),
  `spooled` (`finished_at`, `bytes`), `import_failure` (`expected`, `got`, `bytes`, `at`) and
  `checked_at`. They live in the `dispatch_facts` table of `jobs.sqlite3`. A running job on a
  worker is never settled because the process that followed it stopped: it shows health
  `unverifiable` until its worker answers.
- **Worker lost.** A worker that does not answer leaves the job `running`, `unverifiable`; after
  90 s without an answer a stop request is sent, and only when that also fails is the job `lost`
  (`LOST`). A worker that refuses the main (revoked, or another home answers at its address) or
  has no record of the job makes it `lost` (`WORKER_REVOKED`, `LOST`): whether it still runs
  there cannot be known.
- **Stop unknown.** `jobs cancel ID` on a worker's job asks the worker at once and answers `stop`:
  `sent` when the worker answered, `stop_unknown` when it did not; the job stays `running` until
  the worker says it ended. `jobs cancel ID` again sends the stop again. `jobs cancel ID
  --mark-lost` stops waiting for a stop that was not confirmed (or a worker that is
  `unverifiable`): the job is `lost` (`MARKED_LOST`), a result sent later is not imported, and the
  call that followed it ends.
- **Retry on another worker.** `jobs retry ID --on WORKER|auto|main` runs a `backtest`,
  `optimize` or `data download` again through the placement rules of section 3.3, as one new row
  with `retry_of`; a named worker that cannot take it refuses the retry. Only compute jobs, which
  are deterministic and free of side effects, are retried; a live run, a paper session or a
  command that touches an account never is.
- **Spool replay.** `jobs import ID` asks the job's worker now: a result it keeps is pulled,
  checked and imported (`imported`; the job `succeeded`), a cut download waits (`waiting`), a
  result that fails its hash stays there (`import_failed`, the job `failed` with `IMPORT_FAILED`;
  `jobs import` retries it), an end there settles the job, and a silent worker is
  `unverifiable`. `vth serve` on the main does the same for every job no call follows, at start
  and every 15 s, so results a worker kept while the main was away come in when it returns. The
  answer is `vt.jobs.import.v1` (`job_id`, `answer`, `message`, `job`); exit 1 on
  `import_failed` or `failed`.
- **Main offline.** A worker finishes what runs and keeps the result in its bounded spool;
  `nodes ready` gives `spool` (`running`, `waiting`, `kept`, `bytes`, `cap_bytes`, `cap_jobs`,
  `full`: counts only). Live trading, accounts and the per-account halt stay on the main; nothing
  fails over.
- **Version skew.** Every node call carries `X-VT-Node-Protocol`; a worker outside its range
  answers 409 `VERSION_MISMATCH` with the side to update, as at pairing and in `nodes status`.
- **Revoked node.** When a main unpairs from a worker (`nodes revoke`), the worker stops that
  main's running jobs and drops the results it kept for it.

## 4. Command inventory and checklist

`G` = callable through the gateway. `S` = supports `--ndjson` streaming. Tick when the command
exists, has its text and JSON form and a test.

### 4.1 Framework

- [x] CLI-00 Runner: one decorator gives every command `--json`, `--ndjson`, `--home`, error mapping and exit codes
- [x] CLI-01 Text renderers (table, record, notice, warning) in one module (`cli/render.py`), covered by the command tests
- [x] CLI-02 Envelope, schema names and error codes ([Spec 13](13_CLI.md) section 3), covered by a test per error class (`tests/cli/test_error_codes.py`)
- [x] CLI-03 Progress: stderr bar in a terminal, events with `--ndjson` (percent never decreases, tested), cancel on `SIGINT`/`SIGTERM` (`tests/cli/test_failure_paths.py`: `SIGTERM` cancels a sweep with exit 4, and a `SIGINT` that comes before the command's cancel token exists cancels the command)
- [x] CLI-04 `--help` and `vth version` start within 0.2 s (the budget of `tests/python/test_perf.py`): a call imports only the modules that register its command word (`cli/command_index.py`), and heavy libraries, data and alphas load only when a command needs them (`tests/cli/test_startup.py`)
- [x] CLI-05 Every command has a test that runs it with `--json` and checks the envelope and the text form

### 4.2 Commands

| Group | Command | G | S | Done |
|---|---|---|---|---|
| core | `version`; `vth --version` is an alias: the same text and exit 0 | G | | [x] |
| core | `doctor` (paths, extension, ports, optional tools) | G | | [x] |
| core | `config show` | G | | [x] |
| core | `update check` (`--force`, `--prerelease`) | G | | [x] |
| core | `update install` (`--force`, `--prerelease`; modifies wheel installations only) | G | S | [x] |
| backtest | `backtest` (risk flags), `compare` | G | S | [x] |
| backtest | `check` | G | S | [x] |
| backtest | `backtest`, `check`, `compare`, `optimize` `--interval STR`: the bar interval of the panel instead of the inferred one ([Spec 13](13_CLI.md) section 4.1); a `backtest` with `--book` or `--strategy` refuses it (BACK-15) | G | S | [x] |
| backtest | `optimize` (`--preview` counts the combinations) | G | S | [x] |
| runs | `runs list`, `show`, `export`, `delete`, `compare`, `series` (curves and trade pages for charts), `steps` (the ranked combinations of an optimization) | G | | [x] |
| runs | `runs list --since --until` (`created` in UTC, both included; a date given to `--until` counts whole), `runs series --what returns` (the daily returns of the stored equity table: the engine's day bucketing in the profile time zone, `_core.daily_returns`, every day, never thinned; with `timezone`, `currency` and `initial_cash`), steps of `runs show` and `runs steps` as trials (`id` `<run>#<index>`, `curve_run` on the steps whose curve is kept), an optimization's summary with `best_params` | G | | [x] |
| runs | `runs series RUN --what weights` of a backtest: the stored run weights frame of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 4.1 (`datetime, symbol, quantity, market_value, weight`, one row per bar and held symbol after the bar's fills, the last bar included), `--symbol` keeps one symbol's rows, `--max-points` thins it as the other curves; a backtest stored before the frame existed answers the missing-table error of the other series (`run 'ID' has no 'weights' table.`, the same code and exit); a `strategy_fit` or `strategy_holdout` run keeps its own `weights` table (one row per fold and member, never thinned) (BACK-41) | G | | [x] |
| runs | `runs list --query TEXT` (found, ignoring case, in the run's id, alpha, dataset or profile; `%` and `_` are plain text); `runs list` and `runs show` give `ran_on` (`{worker_id, name, job_id}`) on a run a worker ran, read from the main's job rows (`result_ref`) and the worker's name, absent on a run the main ran; no `runs` column (UX11-05) | G | | [x] |
| runs | `runs list --sort total_return`, `sharpe_ratio`, `max_drawdown` or `trades` (`--asc`: smallest first), beside `created`, `alpha`, `dataset`, `profile` and `duration_ms`; the same keys on `GET /runs`. The figure is read from the run's stored metrics; a run without it (no metrics, metrics that are not valid JSON, a book run for `trades`) is last in both directions, and equal figures go newest first. An unknown key sorts by `created`. `services/run_sorts.py` holds the fixed SQL text of each key (FINAL-47) | G | | [x] |
| runs | `runs steps` gives `running` and `done` (the combinations finished); on a running optimization its steps are the combinations it has finished, unranked, read from the `run_steps` rows each one writes as it ends, and `total` is the combinations of its grid; the end update ranks them as before (UX11-06) | G | | [x] |
| research | `research summary --since --until` (`vt.research.summary.v1`): counts of runs, alphas that ran and strategies in the window from `runs.created`, each alpha's latest succeeded backtest inside it, runs per UTC day; no metric over the window itself (not in the `mobile` scope: it counts strategies) | G | | [x] |
| research | `research summary` gains `profiles` (`[{id, runs, strategies}]`: each profile a run of the window used, with those runs, and the strategies whose newest version pins it; most runs first) (UX11-05) | G | | [x] |
| alerts | `alerts list` (`vt.alerts.list.v1`: `--unread`, `--limit` 0 to 200, `--before`) and `alerts read` (`vt.alerts.read.v1`: `--through`): the alerts the PC recorded ([Spec 30](30_MOBILE_REMOTE.md) section 14.7; in the `mobile` scope, not a bot's or the Father's) | G | | [x] |
| activity | `activity list` (`vt.activity.list.v1`: `--unread`, `--limit` 0 to 200, `--agent`) and `activity read` (`vt.activity.read.v1`: one `al_` and one `ev_` id, `--through`): the alerts and what agents did or ask, in one list ([Spec 30](30_MOBILE_REMOTE.md) section 14.14; in the `mobile` scope, not a bot's or the Father's) | G | | [x] |
| usage | `usage summary --by harness\|model\|day` (`vt.usage.summary.v1`: `--since` included, `--until` excluded): the tokens and the cost of the stored chat turns, with the number of turns whose harness reported none ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.6; in the `mobile` scope and the Father's) | G | | [x] |
| alphas | `alphas list`, `show`, `new` (`--show` previews), `source`, `save`, `delete`, `lint`, `validate`, `library`, `pool`, `suggest-name` | G | | [x] |
| alphas | `alphas evals`, `auto-eval` (`on` only by a person: the local web switch or their own terminal; Spec 29 section 9) | G | | [x] |
| alphas | `alphas eval-run`, `eval-step` (internal: started by `chat send` and the supervisor, not through the gateway; Spec 29 section 9) | | | [x] |
| alphas | `alphas setup NAME` (`vt.alphas.setup.v1`): the run setup the alpha declares, read from its source without running it (`register_alpha(ranges=, targets=, legs=)`, the `data=` recipe and `lookback`): `spec` (params with `min`, `max`, `step`, `grid_from`, `grid_to`; datasets; targets with `status` `supported` or `unsupported`; legs, at most 2, daily; time with the warmup; profiles, a perpetual's `funding` `not modelled` and `funding_bps` null, never 0; matrix `symbols`, `*` for every symbol of the data), the `setup` with `-d`, `-P name=value`, `--grid name=from..to` (`--grid none`: an empty grid), `-p` (repeat; `-p none`: no profile, a refused check), `--symbol`, `--from`, `--to`, `--bar` (one of `time.bars`: the recipe's own first, then every bar its clock can be resampled to; a named dataset has its own only), `--leg-profile LEG=ID` and `--leg-leverage LEG=X` (the `setup.legs`), its `checks` (`refused` or `flagged`: bounds, warmup, no profile, funding not modelled, data symbol not declared, unsupported venue, data not installed, cap, a bar the data has not, a coarser instrument with no clock (`alignment`), a leg leverage above its profile's cap (`reason` `above_cap`)); each instrument of a recipe has `dropped_bars`, the run bars it has no value on, counted from the panel of `align_to` and `tolerance_hours` and the `plan` (cells, trials, estimate). `--run` (`--mode one\|grid`) refuses a refused setup and a run above 200 trials without `--confirm` (the error shows the trials; above 5000 always refused), then runs every cell's trials as stored backtests with the look-ahead pre-check, streaming `cell` events (`queued`, `running`, `done` with the best Sharpe and parameters, `refused`) and `finished`; each run's request keeps the resolved setup under `setup` (source hash, engine version, datasets, cell, values, window). `--lookahead` (RA-10) checks the setup for look-ahead and runs nothing; with `--run` it is refused (`CONFIG_ERROR`). It asks the check of [Spec 06](06_CAUSALITY_AND_PARITY.md) section 3.5 with 5 sampled bars and no lookback check for each cell, one after the other, with the values and the data of the setup, on this machine also when the run goes to a worker, and stops at the first cell that uses future data. `lookahead` is null without the option, else `{status, cells_checked, bars_tested, seconds, text}` with `status` `passed`, `refused` or `skipped` (the setup is refused already, or its data has fewer than two bars); `refused` adds the check `{id: "lookahead:CELL", kind: "lookahead", severity: "refused", text}`. An alpha that fails to run is the error of the command. Every backtest still checks itself before it runs. Not in the `mobile` scope | G | S | [x] |
| alphas | `alphas library --since --until` (`vt.alphas.library.v1` gains `since` and `until`: each alpha's runs, metrics and best Sharpe over the backtests created in the window); `alphas duplicate NAME --to NEW` (`vt.alphas.duplicate.v1`: `{name, duplicate_of, file, etag, import_error}`, the file copied to `NEW.py` with the alpha registered as `NEW`; refused when `NEW` exists or the file registers another alpha); `alphas archive NAME` and `alphas unarchive NAME` (`vt.alphas.archive.v1`, `vt.alphas.unarchive.v1`: `{name, archived, file}`; the file moves to `alphas/.archive/` and back, never over a file; the alpha leaves every list, its runs and kept sources stay). Not in the `mobile` scope; a bot's Father asks first to archive (UX11-05) | G | | [x] |
| editor | `editor complete`, `hover`, `signature` (the alpha editor's language support) | G | | [x] |
| profiles | `profiles list`, `show`, `validate`, `calendar` | G | | [x] |
| catalog | `ta list`, `series-api`, `metrics list` (the Rust registry, bound as `_core.metrics_catalog`) | G | | [x] |
| sources | `sources list`, `groups`, `symbols` | G | | [x] |
| datasets | `data list`, `show`, `preview` (`--offset` pages), `query`, `stats`, `anomalies`, `values`, `bars` (each bucket with its `first` and `last` time and `count`), `merge`, `delete`, `sample`, `import` (path or base64 on stdin), `inspect`, `validate` (the last two read any path, so they are CLI only) | G | | [x] |
| datasets | `data download`, `data refresh` | G | S | [x] |
| datasets | `data live` (feed in the foreground), `data quotes` | G | S | [x] |
| datasets | `data follow ID`, `data follow --list`, `data unfollow ID` (`vt.data.follow.v1`): the datasets `vth serve` keeps current all the time, off by default ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 4.2; not in the `mobile` scope; a bot only after the person confirms) | G | | [x] |
| datasets | `data list --all` (`vt.data.list.v1`, additive fields): the datasets not downloaded too, one row per broker market and bar size (`binance_spot_1m`), with the market's fields and `listed` ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) sections 14 and 15.5, [D-131](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | G | | [x] |
| datasets | `data download --id <market>_<bar>` and `data refresh <market>_<bar>`: download or refresh a broker market's dataset by its symbol list, with no symbols given (Spec 27 section 15.4) | G | S | [x] |
| datasets | `data markets list` (`vt.data.markets.v1`), `set`, `reset` (`vt.data.markets.market.v1`), `find` (`vt.data.markets.find.v1`): the symbol list of each broker market (Spec 27 section 15.6; not in the `mobile` scope; a bot reads `list` and `find`, and `set` and `reset` need the user's confirmation) | G | | [x] |
| alphas | `alphas new --data` and `alphas save <name> --data` with a `universe` (no source file; the answer adds `profiles` and `currency`; Spec 27 section 15.7) | G | | [x] |
| datasets | `data sql` (`vt.data.sql.v1`): one read-only SELECT over one dataset, with a time and a memory limit, on Linux (Spec 27 section 13; not in the `mobile` scope or a bot's) | G | | [x] |
| datasets | `data sql --store MARKET:INTERVAL SQL` (`vt.data.sql.v1`): the same over the stored bars of a broker market of one source market (`binance_spot:1d`), or of `SOURCE/MARKET` (`dnse/hose:1m`), at `1m` or `1d` (Spec 27 section 13; not in the `mobile` scope or a bot's, as `data sql`) | G | | [x] |
| datasets | `data export` (`vt.data.export.v1`): `--to <folder>` writes any path, so only in a terminal; `--stdout --base64` through the gateway (Spec 27 section 11.7; not in the `mobile` scope or a bot's) | G | | [x] |
| datasets | `data cache status` (`vt.data.cache.status.v1`): what the data cache holds, in the process that answers and the other live ones (Spec 27 section 12.7; not in the `mobile` scope or a bot's) | G | | [x] |
| datasets | `data cache set [--budget-mb N] [--sql-memory-mb N] [--sql-timeout-s N]` (`vt.data.settings.v1`): the memory budget of the data cache and the limits of dataset queries (Spec 27 section 12.7; not in the `mobile` scope or a bot's) | G | | [x] |
| datasets | `data cache clear` (`vt.data.cache.status.v1`): empties the cache of the process that runs it (Spec 27 section 12.7; not in the `mobile` scope or a bot's) | G | | [x] |
| store | `ohlcv catalog`, `query`, `bars`, `panel`, `delete`, `sync` | G | | [x] |
| paper | `signal` (with `--holdings`) | G | | [x] |
| paper | `paper start` | G | S | [x] |
| paper | `paper status`, `pause`, `resume`, `stop`, `table` | G | | [x] |
| chat | `chat harnesses`, `chat harnesses set`, `chat models`, `chat reasoning` | G | | [x] |
| chat | `chat harnesses` rows gain `provider_id`, `state` (`ready`, `needs-login` after a turn failed for its sign-in, `not-installed`), `hint`, `models` (the fixed list of its plugin, or the list `chat models` cached; `models_source` `static`, `cache` or `none`; no harness program is started), `efforts`, `default_effort` and `color` (the token `harness.<id>`); `chat harnesses set --effort` sets the effort a new session starts with (checked against the known efforts; empty removes it). A chat's `/model` and `/effort` are `chat sessions harness ID --model --reasoning` | G | | [x] |
| chat | `chat sessions list`, `chat sessions show`, `chat sessions new`, `chat sessions rename`, `chat sessions delete`, `chat sessions home`, `chat sessions renew`, `chat sessions harness` ([Spec 29](29_CHAT_HARNESSES.md) section 5.2); a session has `work`, what the chat is doing: `working`, `waiting`, `failed` or `done` (section 5.4 there); `chat sessions show` gives the rows of a running turn, `ms` on a tool call and `attachments` on a question, and `chat sessions list` gives `suggestions` (sections 5.1, 5.4 and 5.5 there) | G | | [x] |
| chat | `chat search` | G | | [x] |
| chat | `chat send` | G | S | [x] |
| chat | `chat files add SESSION --name NAME -` (`vt.chat.files.add.v1`: `{session_id, added, file, files}`, each file `{name, kind, mime, bytes, sha256}`; `--base64` when standard input holds base64): copies the file from standard input into the session's folder, at most 10 files of 10 MiB, of a type its bytes prove under a matching extension, under a plain name that stays in the folder; the same name with other bytes is refused. `chat send --file NAME` (repeat; `claude` and `codex` only) hands those files to the harness, which sends them to its model provider; `chat send` gains `attachments`. `chat pictures SESSION [ID...]` (`vt.chat.pictures.v1`): the pictures the agent wrote to `VT_CHAT_PICTURES_DIR`, as `img:<id>` in base64, PNG, JPEG, GIF or WebP proven by their bytes, at most 2 MiB each; no id lists them without bytes. Not in the `mobile` scope; denied to the Father, and `chat send --file` too ([Spec 29](29_CHAT_HARNESSES.md) section 6.4, UX11-38) | G | | [x] |
| remote | `remote pair` (`vt.remote.pair.v2`; `--scope` `mobile` or `operator`, [Spec 42](42_DISTRIBUTED_MODE.md) section 3.2): through the gateway in local mode only; not in the `mobile` scope or a bot's ([Spec 30](30_MOBILE_REMOTE.md) sections 5.6 and 12.5) | G | | [x] |
| remote | `remote devices` (`vt.remote.devices.v1`): through the gateway in local mode only; not in the `mobile` scope or a bot's ([Spec 30](30_MOBILE_REMOTE.md) sections 5.6 and 12.5) | G | | [x] |
| remote | `remote revoke` (`vt.remote.revoke.v1`): through the gateway in local mode only; not in the `mobile` scope or a bot's ([Spec 30](30_MOBILE_REMOTE.md) sections 5.6 and 12.5) | G | | [x] |
| remote | `remote status` (`vt.remote.status.v1`): through the gateway in local mode only; not in the `mobile` scope or a bot's ([Spec 30](30_MOBILE_REMOTE.md) sections 5.6 and 12.5) | G | | [x] |
| remote | `remote rename` (`vt.remote.rename.v1`): gives a paired device a new name (`--name`, 1 to 64 characters) and answers its `remote devices` row; through the gateway in local mode only; not in the `mobile` or `operator` scope or a bot's | G | | [x] |
| remote | `serve --remote` ([Spec 30](30_MOBILE_REMOTE.md) section 5) | | | [x] |
| jobs | `jobs list` (`vt.jobs.list.v1`), `jobs places` (`vt.jobs.places.v1`, section 3.3), `jobs show` (`vt.jobs.show.v1`), `jobs cancel` (`vt.jobs.cancel.v1`): the job registry of section 3.1; not in the `mobile` scope | G | | [x] |
| jobs | `jobs retry` (`vt.jobs.retry.v1`): runs a failed, cancelled or lost compute job again (section 3.1); not in the `mobile` or `operator` scope, never a bot's | G | S | [x] |
| jobs | `jobs import` (`vt.jobs.import.v1`): asks a job's worker now and takes the result it keeps (section 3.4); not in the `mobile` or `operator` scope | G | | [x] |
| nodes | `nodes pair-code` (`vt.nodes.pair_code.v1`), `nodes add` (`vt.nodes.add.v1`), `nodes list` (`vt.nodes.list.v1`), `nodes status` (`vt.nodes.status.v1`), `nodes revoke` (`vt.nodes.revoke.v1`), `nodes ready` (`vt.nodes.ready.v1`), `nodes rename` (`vt.nodes.rename.v1`, `NAME_TAKEN` when another active worker has the name), `nodes self` (`vt.nodes.self.v1`: role, node id, name, version, protocol range, workers); `nodes add --check` asks the worker who it is and the seconds left on the code and keeps nothing; a refused code answers `PAIR_CODE_WRONG` (`tries_left`), `PAIR_CODE_USED`, `PAIR_CODE_EXPIRED` or `PAIR_RATE_LIMITED` (`retry_after`), a node id that is this main's or another worker's `NODE_ID_CLASH`: workers of distributed mode (section 3.2); through the gateway in local mode only, not in the `mobile` or `operator` scope or a bot's (`nodes ready` is the one `worker` command) | G | | [x] |
| nodes | `nodes reset-id` (`vt.nodes.reset_id.v1`): a new node id for a copied home, at a worker's own console only (not through the gateway); refused while a main is paired with it or while it has workers | | | [x] |
| bots | `bots list`, `show`, `create`, `edit`, `enable`, `disable`, `delete`, `move`, `audit`; `bots agent show`, `set`, `reset`; `bots soul show`, `set`, `reset`; `bots profile show`; `bots templates list`, `show`; `bots skills list`, `show`, `set`, `delete`; `bots shared-skills list`, `show`, `set`, `delete`; `bots memory list`, `show`, `set`, `append`, `delete`; `bots files list`, `read`, `write`, `delete` ([Spec 31](31_BOT_MODE.md) section 7.3) | G | | [x] |
| bots | `bots skills list` items gain `overridden: null`, and `hidden` lists the shared and built-in skills a higher source hides (own, then shared, then built in), each with `overridden` set to the winning source; deleting a shared skill is `bots shared-skills delete`, which the Father asks the person to run | G | | [x] |
| bots | `bots migrate` ([Spec 39](39_BOT_DOCK.md) section 5; not a gateway command) | | | [x] |
| bots | `bots list` items gain `replying` (a turn of the bot runs), `paused` (every schedule of an enabled bot that is not done is paused) and `last_spoke_at` (its newest answer); `bots needs` (`vt.bots.needs.v1`): the failed schedule runs, the confirmations, the questions a chat ends with ([Spec 31](31_BOT_MODE.md) section 7.1) and the share requests that wait for the person, and `closed`; `--seen` closes the runs, confirmations and questions listed; `bots skills enable`, `disable` (`vt.bots.skills.switch.v1`): a per-bot switch in `<bot>/.vt/skill-switch.json`, and a skill that is off is not copied into the turn; `bots skills list` items gain `enabled`, `blocked_reason` and `new`; `bots shared-skills request` (`vt.bots.shared_skills.request.v1`), `pending` (`vt.bots.shared_skills.pending.v1`), `approve`, `deny` (`vt.bots.shared_skills.answer.v1`): a bot asks to share its own skill or to delete a shared one, and the person answers; `approve` is a command the Father asks the person to run. None is in the `mobile` or `operator` scope (UX11-12) | G | | [x] |
| bots | `bots templates list`, `show` items gain `role`, `department`, `harness`, `model` (the name the picker shows), `head`, `reach`, `avatar` (`style`, `tint`), `available` and `reason`; `bots create --template` refuses a template that is not available (`BOT_INVALID`, reason `unavailable`) and gives the bot the template's mark. `bots avatar` (`vt.bots.avatar.v1`): the picture of a bot, `--style` 0 to 7 and `--tint` 0 to 5 or `--custom '#rrggbb'` (a colour of one's own, not on the phone) for a generated mark, or `--file -` for a PNG, JPEG or WebP picture of at most 256 KiB (by its bytes; raw or base64 on standard input), kept in `<bot>/.vt/` only; `--read` adds the picture as `base64`. Not in the `mobile` or `operator` scope (UX11-13) | G | | [x] |
| departments | `departments list`, `show`, `create`, `edit`, `delete` ([Spec 31](31_BOT_MODE.md) section 7.4) | G | | [x] |
| bots schedules | `bots schedules list`, `show`, `add`, `edit`, `pause`, `resume`, `delete`, `preview`, `status`, `config` ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10) | G | | [x] |
| bots schedules | `bots schedules run`, `runs` ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10.10; `run` streams) | G | S | [x] |
| bots schedules | `bots schedules run-due`, `daemon` ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10.12; not gateway commands) | | | [x] |
| bots schedules | `bots schedules add`, `edit` take `--command NAME`: a schedule of kind `command` runs a command registered for the bot with no chat turn, refused with `-`, `--prompt-file`, `--harness`, `--model` or `--reasoning` (`SCHEDULE_INVALID` reason `kind`), and `--on WORKER` (default `main`; refused with reason `on` for `auto`, a prompt, or a command that uses secrets or a working directory; [Spec 42](42_DISTRIBUTED_MODE.md) section 4.1); `bots schedules log BOT RUN_ID [--tail N]` (`vt.bots.schedules.log.v1`): the run log of one command run, for the callers that may read `runs` of that bot, not in the `mobile` scope ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) sections 10.6, 10.17) | G | | [x] |
| bots commands, bots secrets | `bots commands add BOT NAME --program P [--arg A]... [--file F]... [--secret-env N]... [--secret-out N]...` (`vt.bots.commands.add.v1`), `bots commands list BOT` (`vt.bots.commands.list.v1`, each item with `state` `ok` or `changed`), `bots commands remove BOT NAME` (`vt.bots.commands.remove.v1`); `bots secrets set BOT NAME` (`vt.bots.secrets.set.v1`, the value on standard input or a hidden prompt), `bots secrets list BOT` (`vt.bots.secrets.list.v1`, names only), `bots secrets delete BOT NAME` (`vt.bots.secrets.delete.v1`). `add` and `set` work only on a command the person types on their own terminal: the gateway and the server get `BOT_FORBIDDEN` reason `terminal`, bots `BOT_CONFIRM_REQUIRED` reason `terminal`, the `mobile` and `operator` scopes `FORBIDDEN_COMMAND` reason `terminal`, each naming the command to type ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10.16). Error codes, exit 1: `COMMAND_NOT_FOUND` (not registered), `COMMAND_CHANGED` (a pinned file or the definition changed), `COMMAND_INVALID` (a bad definition, name, argument or secret value), `COMMAND_IN_USE` (a schedule runs it), `SECRET_MISSING` (a secret is not stored or does not decrypt) | G | | [x] |
| bots schedules | `bots schedules board` (`vt.bots.schedules.board.v1`): the runs and the fire times to come of every schedule over 24 hours or 7 days ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 10.15; not in the `mobile` scope or a worker's or head's) | G | | [x] |
| connectors | `connectors list`, `show`, `add`, `accounts`, `auth`, `enable`, `disable`, `halt`, `resume`, `remove`, `doctor`, `account`, `instruments`, `submit`, `cancel`, `orders`, `fills` ([Spec 33](33_LIVE_CONNECTORS.md) section 10) | G | | [x] |
| connectors | `connectors log` (`vt.connectors.log.v1`): an account's orders and events, newest first ([Spec 33](33_LIVE_CONNECTORS.md) section 14.6, CCR-33-7; read-only, not in the `mobile` scope) | G | | [x] |
| connectors | `connectors watch` (`vt.connectors.watch.v1`): follows an account through its event stream until it is stopped, with one `state` or `changed` event for each change ([Spec 33](33_LIVE_CONNECTORS.md) section 14.12, CCR-33-22; read-only, not in the `mobile` scope, never a bot's) | G | S | [x] |
| exec | `exec run` ([Spec 35](35_EXECUTION_MODEL.md) section 13; dry run by default, `--live` sends; `--param KEY=VALUE` sets an option the algorithm declares; not in the `mobile` or `operator` scope, never a bot's) | G | | [x] |
| exec profiles | `exec profiles list` (`vt.exec.profiles.list.v1`), `exec profiles show ID[@VERSION]`, `exec profiles check FILE` (`-` for standard input; a path only on a command a person types), `exec profiles save FILE` and `exec profiles remove ID[@VERSION] [--yes]` (`vt.exec.profile.v1`): the execution profiles on this computer, and `exec profiles use ACCOUNT [ID[@VERSION]\|none]` (`vt.exec.profiles.choice.v1`): the one an account follows ([Spec 44](44_EXECUTION_PROFILES.md) sections 7 and 12). None sends or plans an order. A bot and the `mobile` and `operator` scopes have `list`, `show` and `check`, and read with `use ACCOUNT`; `save`, `remove` and a pick with `use` run only on a person's own terminal | G (`save`, `remove`, a pick: terminal only) | | [x] |
| live | `live drift` (read only: the order audit and the paper state, no venue call; [Spec 33](33_LIVE_CONNECTORS.md) section 10.2) | G | | [x] |
| live | `live start`, `live status`, `live stop` (`vt.live.session.v1`; `live start` runs the session in a process of its own and returns once it runs, with `--foreground` it is the session and streams, never a bot's; `--orders-checked` settles the orders without a known result by the word of a person at a terminal, and is refused to everybody else): the live session runner, demo accounts only ([Spec 33](33_LIVE_CONNECTORS.md) section 14.8, CCR-33-10; not in the `mobile` or `operator` scope; bots use all three without a confirmation) | G | S | [x] |
| export | `export keys create`, `list`, `show`, `revoke` ([Spec 38](38_LIVE_EXPORT.md)) | G | | [x] |
| export | `export act list` (`vt.export.act.grants.v1`), `export act revoke` (`vt.export.act.revoke.v1`), `export actions list` (`vt.export.actions.v1`), `show` and `deny` (`vt.export.action.v1`), `log` (`vt.export.actions.log.v1`) ([Spec 38](38_LIVE_EXPORT.md) section 7.4) | G | | [x] |
| export | `export act grant` (`vt.export.act.grant.v1`) and `export actions confirm` (`vt.export.action.v1`): not through the gateway; they run only in a terminal ([Spec 38](38_LIVE_EXPORT.md) sections 7.4.1 and 7.4.3) | | | [x] |
| plugins | `plugins list` (`vt.plugins.list.v1`, [Spec 37](37_PLUGIN_PACKAGES.md)) | G | | [x] |
| plugins | `plugins install`, `plugins update`, `plugins remove`, `plugins pin`, `plugins unpin` (`vt.plugins.change.v1`): not through the gateway; they run only on a person's own terminal ([Spec 37](37_PLUGIN_PACKAGES.md) section 5). `plugins install --starter [crypto\|vietnam\|global\|execution]` and `--missing` (`vt.plugins.install.set.v1`, `--yes`, `--dry-run`): a set of plugins after one question (Spec 37 section 16.4) | | S | [x] |
| plugins | `plugins js-list` (`vt.plugins.js.list.v1`, [Spec 41](41_EXTENSION_INTERFACES.md) section 9.3) | G | | [x] |
| plugins | `plugins catalog [--kind js\|python\|connector\|profile\|dataset\|all]` (`vt.plugins.catalog.v1`, the listing of `GET /api/v1/plugins/catalog`: every catalog item with `installed`, `tier` and `hosts`; read-only, it reads the catalog through the same local copy as the Plugins page; not in the `mobile` scope or a bot's; [Spec 41](41_EXTENSION_INTERFACES.md) section 16.1, CCR-41-13) | G | | [x] |
| plugins | `plugins js-install`, `plugins js-remove`, `plugins js-update`, `plugins js-use`, `plugins js-pin`, `plugins js-unpin`, `plugins js-prune` (`vt.plugins.js.change.v1`): not through the gateway; they run only on a person's own terminal ([Spec 41](41_EXTENSION_INTERFACES.md) section 8.2) | | S | [x] |
| plugins | `plugins js-versions` (`vt.plugins.js.versions.v1`), `plugins js-outdated` (`vt.plugins.js.outdated.v1`): not through the gateway; they read the plugin catalog from its repository and run only on a person's own terminal. `plugins source list` (`vt.plugins.source.list.v1`) prints the shipped list of sources and sends nothing ([Spec 41](41_EXTENSION_INTERFACES.md) sections 9.6, 9.7, 15.4) | | S | [x] |
| plugins | `plugins entry [--version V]` (`vt.plugins.entry.v1`: the README text, the change log and the pictures of one version, the latest without `--version`, read at its release; [Spec 41](41_EXTENSION_INTERFACES.md) section 15.6), `plugins asset` (`vt.plugins.asset.v1`), `plugins offers` (`vt.plugins.changes.v1`), `plugins js-file` (`vt.plugins.js.file.v1`), `plugins js-datasets` (`vt.plugins.js.datasets.v1`), `plugins js-history` (`vt.plugins.js.history.v1`): with `plugins catalog`, the reads of the Plugins page and a JS plugin's tab, for the desktop app, which has no REST API; not in the `mobile` scope or a bot's; they change nothing, and `plugins offers` reports every kind as changed only by a command typed in a terminal ([Spec 41](41_EXTENSION_INTERFACES.md) sections 8, 15, 16) | G | | [x] |
| strategies | `strategies fit` (`--file`, or `--request-json`; `--until correlation`; `--from-version NAME@V --end DATE`), `holdout` and `reproduce` (jobs), `save`, `list`, `show`, `diff`, `history` ([Spec 40](40_STRATEGIES.md) section 11; not in the `mobile` scope; a bot reads only `diff`). A fit and a look are runs of kind `strategy_fit` and `strategy_holdout`: `runs series` also gives their `equal_weight`, `weights`, `contributions` and `members`, and under the `remote` origin `runs` leaves them out and answers them as unknown ids (Spec 40 section 10.4) | G | S | [x] |
| strategies | `strategies assign` (`--mode paper\|live`, `--symbol S` repeatable: Spec 40 section 10.6), `unassign` (`vt.strategies.assign.v1`: a preview, then `--confirm`; through the gateway in local mode only; not in the `mobile` scope or a bot's; Spec 40 section 10.2) | G | | [x] |
| strategies | `strategies returns --target SYMBOL --candidates A,B` (`vt.strategies.returns.v1`, the Returns view: the daily returns of `runs series --what returns` for each candidate, an alpha read as its newest succeeded backtest whose request trades `range.symbols` = `[SYMBOL]`, or a backtest run id; on the days they share, with their correlation; `research_only: true`, `profile: null`, an id `rv_` and 16 hex that `strategies assign`, `paper start` and `live run` refuse as `research_only`; refused as `STRATEGY_INVALID` with `details.reason` `candidates`, `no_backtest`, `mixed_targets`, `mixed_datasets`, `mixed_timezones` or `too_few_days` under `--min-days`, 120 by default; with `--method equal\|inverse_vol\|risk_parity`, and `--cap`, `--floor` and `--max-change`, which need it, the new field `combined` holds the candidates combined under weights fitted walk-forward, else it is null; that adds the reasons `walk_forward` and `weights`, and nothing is stored either way, [Spec 40](40_STRATEGIES.md) section 18), `strategies methods` (`vt.strategies.methods.v1`: `equal`, `inverse_vol`, `risk_parity` with the parameters `cap`, `floor`, `max_change` as a form reads them), `strategies method-check FILE\|-` (`vt.strategies.method_check.v1`: a combine method written as code checked with the alpha import rules and the shape of a method, never imported or run; exit 1 when a problem is an error). Not in the `mobile` scope or a bot's (Spec 40 section 10.4). `alphas pool --weights` names the method `inverse_vol`; `inverse-vol` stays an alias | G | | [x] |
| strategies | `strategies list --since --until`: each item gains `fit_in_window` (its newest version created in the window, the head `newest` has, or null), `warnings` (that fit's) and `refit_due` (the newest version's); each head gains `refit_due`. `strategies method-templates` (`vt.strategies.method_templates.v1`: `items` of `{id, name, group, summary, source}`, three templates and the three built-ins as code, text only and never run; each passes `strategies method-check`). Not in the `mobile` scope or a bot's (UX11-05) | G | | [x] |
| alphas | `alphas versions NAME` (`vt.alphas.versions.v1`: `{name, items}`, each item `source_hash`, `first_saved` and `origin`, newest first) and `alphas source NAME --hash H` (`path` is null: a stored source is no file) ([Spec 40](40_STRATEGIES.md) section 8.2) | G | | [x] |
| alphas | `alphas show` gains `owner` (`{kind, id, name}`: `person` or `agent`, or null when it is not known), read from who first saved a source under the name; `alphas new`, `save` and `duplicate` keep the actor of the command ([Spec 40](40_STRATEGIES.md) section 8.2; FINAL-47) | G | | [x] |
| backtest, paper | `backtest --strategy NAME@V` (`--from`, `--to`, `--initial-cash`), `paper start --strategy NAME@V`: a saved version under its own profile and settings, refused with any option that would change them; `backtest` and `paper status` add the version, its `members` and the `residual` (Spec 40 sections 6, 10.1 and 11.1) | G | S | [x] |
| live | `live run --strategy NAME@V` (`vt.live.run.v1` gains `strategy`, `members`, `switch_deferred` and `run_mode`): an account that has a version decides with it and `--alpha` is refused on it; `--strategy` names any version with `--dry-run` (a shadow run) and only the account's own with `--live`; not a gateway command, as `live run` is not ([Spec 40](40_STRATEGIES.md) sections 10.1 and 10.2) | | | [x] |
| live | `live slot ACCOUNT` (`vt.live.slot.v1`; `--choices alpha\|strategy\|portfolio`, `--query`): the version the account runs as a run slot (an alpha is a version of one member), the change waiting for its bar, the sources (a portfolio is `later`) and the gates `reproduce`, `paper`, `bars`, `sandbox`, `holdout` with their counts (`parts`: done of total days, bars or fills; a sandbox account asks for `reproduce` and `paper`), the mode and the symbols it runs (`run_mode`, `picked`) and what the account allows (`modes`; [Spec 40](40_STRATEGIES.md) section 10.6). Read only, no venue call; a change is `strategies assign` and a stop `strategies unassign`, with every gate, and no path skips them. Not in the `mobile` scope or a bot's | G | | [x] |
| connectors | `connectors accounts` rows gain `strategy: {active, pending}`, each `NAME@V` or `null` ([Spec 40](40_STRATEGIES.md) section 11.1) | G | | [x] |
| connectors | `connectors venues` (`vt.connectors.venues.v1`, also `GET /api/v1/connectors/venues`): the ten venues of the account center with `readiness` (`not_installed`, `needs_setup`, `ready`), the fields and auth steps of their connectors (none while the package is not installed), the package to install, `missing` (each connector whose plugin is not installed: `connector`, `environment`, `plugin`, `listed`, `message`), `reads_only` (the environments whose connector has no right to order), the number of accounts, `owner` and `tier`; reads no network. `connectors list` rows gain `owner` and `tier` (`official` or `community`, from the distribution that ships the connector). `connectors positions --by account\|symbol` (`vt.connectors.positions.v1`): every account's positions from its snapshot, or summed by symbol and currency (never across currencies), with the accounts the venue could not answer for under `errors`. Neither is in the `mobile` scope | G | | [x] |
| connectors | `connectors account` and `connectors positions` gain the notional, the unrealized profit, the time and source of the mark and `unknown` (why a figure is null); `connectors account --day` adds `day`, the profit and loss of the trading day ([Spec 33](33_LIVE_CONNECTORS.md) section 10.3; `--day` is not in the `mobile` scope) | G | | [x] |
| connectors | `connectors test CONNECTOR` (`vt.connectors.test.v1`: `connector`, `environment`, `account`, `accepted`, `authenticated`, `step`, `kept: false`): signs in once with the fields of `--fields-file -` (or a 0600 file, or `--field`) at the venue's own auth host and keeps nothing: no account, no secret, no draft, no job-registry input; a refused sign-in is `CONNECTOR_AUTH_FAILED`. `connectors add --verify` signs in on the account held in memory and saves it only once the venue accepted the credentials; the change gains `step` (null once signed in, else the step that waits for a code). `connectors auth --resend` submits the pending step without its code, which asks the venue for a new one where every code field of that step is optional (DNSE `email_otp`); a select left out takes its default; another venue answers `RESEND_UNSUPPORTED` (`details.step`), and a venue that can send but has no code waiting `CONNECTOR_CONFIG` (`field: resend`). `connectors test` is not in the `mobile` or `operator` scope or the Father's | G | | [x] |
| connectors | `connectors doctor` streams one `check` event per check (`done`, `total`, `check`, `ok`) before its result, and keeps the verdict of each run in `<connector>-<account>.health.json` of the home's `connectors` folder: `at`, `ok` and the names of the failed checks, never a detail or a value. `connectors accounts` rows gain `health: {state, at, ok, failed}`, `state` being `ok`, `warning` (a check failed) or `unchecked` (never checked, or the account was added again under its name) | G | S | [x] |
| datasets, profiles | `data list`, `data show` and `profiles list` rows gain `tier` (`official` or `community`), `owner` and `plugin`: a dataset or profile vth installed from a catalog item carries the item's owner; any other row is `official` with no owner ([Spec 41](41_EXTENSION_INTERFACES.md) section 15) | G | | [x] |
| examples | `examples generate [--force]` (`vt.examples.generate.v1`, one `vt.examples.step.v1` line per step with `--ndjson`; [Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8; not in the `mobile` scope or a bot's) | G | S | [x] |
| examples | `examples status` (`vt.examples.status.v1`; [Spec 18](18_AGENT_SKILL_AND_SETUP.md) section 8.3; not in the `mobile` scope; of the bots only the Father's, section 8.9) | G | | [x] |
| examples | `examples list` (`vt.examples.manifest.v1`), `examples setup` (`vt.examples.setup.v1`) and `examples undo` (`vt.examples.undo.v1`), one `vt.examples.fund_step.v1` line per change with `--ndjson`: the example fund ([Spec 18](18_AGENT_SKILL_AND_SETUP.md) sections 8.6 to 8.9; not in the `mobile` scope; the Father reads `list` and asks the person to run the other two). `examples setup` first offers the plugins its accounts lack, to a person on their own terminal only; `--yes` skips the question (Spec 37 section 16.5) | G | S | [x] |
| clients | `serve`, `ui` (serve and open the browser), `tui` (start the terminal UI) | | | [x] |
| clients | `worker --stdio`: the desktop app's long-lived worker (`vt.worker.v1`, which it never prints: its output is the answers of section 5.3, APP-08; not a gateway command, refused to the `mobile` scope and denied to every bot; the app's side is built, `apps/desktop/src-tauri/src/worker.rs`, APP-08) | | S | [x] |

### 4.3 Engine features the commands expose

- [x] ENG-01 Weight pipeline: position mode, asset cap, sector cap, balance, gross limit ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 3), Rust
- [x] ENG-02 Stops: stop loss, take profit, trailing, ATR, time stop, `INTRABAR` and `NEXT_BAR`, re-entry rule, Rust
- [x] ENG-03 Circuit breakers: drawdown halt, daily loss pause, Rust
- [x] ENG-04 `RiskState` with `to_dict` / `from_dict` (paper trading restart), Rust
- [x] ENG-05 Risk options reach `backtest`, `optimize` and `check` (`--risk FILE`, single-field flags, `--sectors FILE`)
- [x] ENG-06 `compare` (`vth compare`): raw, managed and benchmark variants ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 7)
- [x] ENG-07 Run result carries the stop and breaker events and the rule counts
- [x] ENG-08 Paper trading core: bar buffer, replay and followed-dataset feeds (a `vth data live` process keeps a dataset current; `--feed live:SOURCE:MARKET:SYMBOLS[:INTERVAL]` downloads recent history and follows the source with a live thread), simulated broker over `Simulator::step`, loop, order limits, state in SQLite, restart by replay, control table, `STOP` file ([Spec 15](15_PAPER_TRADING.md)). Open: stale-bar rule is tested only through the option, `vth signal --holdings`
- [x] ENG-09 Replay parity (tested: fills equal the backtest's on 240 bars; restart gives the same fills and ids): paper replay fills equal the backtest fills
- [x] ENG-10 `PySimulator` binding (`_core.Simulator`) (one step per call) so Python can drive `Simulator::step`

## 5. Clients

All clients run `vth` (spawn) or call the gateway; none imports the core.

### 5.1 Terminal UI (`apps/tui`, Rust, `ratatui` + `crossterm`)

Chosen because it is a single static binary that needs no Python, and `ratatui` with an event
loop and a draw function per widget is the idiomatic way to write a Rust TUI.

- [x] TUI-00 Crate `apps/tui` outside the core workspace; `vth tui` starts it; it finds `vth` through `--cli PATH`, `VT_CLI` or `PATH`; `--pbt` and `VT_PBT` still work until 0.3.0 <!-- legacy name until 0.3.0 -->
- [x] TUI-01 One `Backend` trait over `vth <args> --json` / `--ndjson`; a fake backend for tests
- [x] TUI-02 Event loop: input, ticks and backend events on channels; the UI thread never blocks on a command
- [x] TUI-03 Screens: Overview, Alphas (library, source view), Runs (list, detail with equity sparkline and metrics), Datasets (list, preview), Paper (status, positions, pause/resume/stop/flatten keys), Connectors (accounts, the account snapshot, the auth step `a`, the doctor checks `d`, cancel an order `c`), Download (a form that starts `data download` as a job), Jobs, Chat (harnesses, sessions, a conversation with its model and reasoning)
- [x] TUI-04 Keys: `Tab`/numbers switch screens, `j`/`k` and arrows move, `Enter` opens, `/` filters, `r` runs, `c` cancels, `?` help, `q` quits; every key is listed in the help overlay
- [x] TUI-05 Terminal state restored on exit, on panic (`ratatui::init` hook) and on `SIGTERM`/`SIGHUP` (checked in a pseudo-terminal); resize is redrawn on the next event
- [x] TUI-06 Screen tests of each screen with `ratatui::backend::TestBackend` (`apps/tui/src/app.rs`: overview, switching, selection and filter, run detail, dataset preview, alpha source, paper and its keys, connectors and the auth step, the download form, a job, the chat screen, help, quit)

### 5.2 Web UI (`web/`, Vite + React + TypeScript)

- [x] WEB-00 One client module `src/api/cli.ts`: `run(argv)` returns the typed `data`, `stream(argv, onEvent)` for `--ndjson`, cancel; types in `src/api/commands.ts`
- [x] WEB-01 Migrate each page to `cli.run`/`cli.stream`: Overview, Alphas (library, pool, dialog, new-alpha wizard), Alpha Studio (editor language support through `editor *`), Runs, Run detail, Optimize, Datasets, Dataset view, Download, OHLCV store, Profiles, Jobs tray
- [x] WEB-02 New pages that the CLI already offers: a risk panel in Alpha Studio, Compare (raw, managed, benchmark) in Studio, a Paper trading page (start, status, positions, equity, pause, resume, stop). the Optimize page has the same risk panel
- [x] WEB-03 No page imports `openapi-fetch` or generated REST types: `web/src/api/types.ts` is hand-owned and the browser tests seed through the gateway. The REST routes are marked `deprecated` in OpenAPI and kept only because `tests/api` exercises the services through them; deleting them means moving those tests to the service or CLI level first
- [x] WEB-04 Unit tests for the client module (`web/tests/cli.test.ts`); all 15 Playwright flows pass
- [x] WEB-05 The client works the same in a browser (gateway) and in the desktop app (Tauri transport); checked by running the app under Xvfb (gateway over HTTP) and in the desktop app

### 5.3 Desktop app (`apps/desktop`, Tauri 2, same React UI)

- [x] APP-00 `apps/desktop/src-tauri`: window, tray menu, single instance, window state
- [x] APP-01 The webview loads the built `web/dist`; the transport is chosen at runtime (the Tauri commands). The app hosts no gateway: it runs `vth` on this computer, through its worker (APP-08), or, once paired as a remote of a main, sends each allow-listed command to that main's gateway (`apps/desktop/src-tauri/src/remote/`, section 3.2, [D-140](24_DECISIONS_AND_OPEN_QUESTIONS.md))
- [x] APP-02 Tauri commands (`pbt_run`, `pbt_stream`, `pbt_cancel`, `app_status`, `app_set_config`, and the updater's `app_check_update`, `app_install_update`, `app_restart`; no `gateway_*` commands): `pbt_run(argv)` -> envelope, `pbt_stream(argv, channel)` -> events, `pbt_cancel(call_id)`; argv is checked against the command allow-list of section 4.2, so the webview cannot run anything else
- [x] APP-03 The `vth` executable is found by setting, `VT_CLI` (`VT_PBT` until 0.3.0), `PATH` (`vth`, then `pbt`), then a development `.venv`; the Setup page opens first when it is missing. A bundled sidecar is open (APP-07) <!-- legacy name until 0.3.0 -->
- [x] APP-04 Data directory: the app's own data directory by default, changeable in Setup and stored in the app config
- [x] APP-05 Capabilities file grants only what is used (shell scoped to `vth`, dialog for the data directory); CSP set
- [x] APP-06 `tauri build` produces a deb on Linux (built here: 7 MiB; the window was run headless under Xvfb); `.github/workflows/release.yml` builds the bundles on Linux, macOS and Windows, and `.github/workflows/apps-desktop.yml` checks the Rust code on Linux. No release has been built yet; AppImage, dmg and msi are untested
- [x] APP-07 Docs: build prerequisites per OS (`apps/desktop/README.md`) and `apps/desktop/scripts/build_sidecar.py` (PyInstaller, merged with `tauri.sidecar.conf.json`); the app finds a sidecar next to its executable
- [x] APP-08 One long-lived worker (the worker is built, [D-120](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #620; the app's side, `apps/desktop/src-tauri/src/worker.rs`, starts it, restarts it and falls back, issue #647). The app starts one `vth worker --stdio` and sends it every allow-listed command instead of spawning one `vth` per command, so the worker's data cache ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 12) serves every backtest while the app is open. A request is one NDJSON line on stdin, `{"id": "c_17", "argv": ["backtest", "--alpha", "mom_demo"], "stdin": null, "stream": false}`; the worker answers with the command's envelope, `{"id": "c_17", "envelope": {...}}`, or with `stream` true its events, `{"id": "c_17", "event": {...}}` one line each, a `start` event first and the `result` or `error` event last (a cancelled call ends `cancelled`, then `error` with the code `CANCELLED`, as the gateway streams); `{"cancel": "c_17"}` cancels that call and no other, and the id of a call that is gone is ignored. Commands run in threads, at most `max_jobs` at once, the others wait in the order they came, all through `runner.run_in_process` and one `runner.Shared` as the gateway does, so a command that is not a gateway command is refused (`USAGE`). It opens no port, no socket and no file of its own: only the app's pipes reach it. The argv is still checked against the allow-list in the app (APP-02). When the worker exits, the calls in flight end with an `INTERNAL` envelope ("the vth worker stopped") and the next call starts a new worker; when a worker cannot start, the app spawns one `vth` per command, as today (a worker counts as not started when it cannot be spawned or answers no first `version` call within 60 seconds; the app tries again after 30 seconds). The worker starts on the first call, not when the app opens; there is one for the app, and a new `vth` path or data directory in Setup starts another while the old one finishes its calls; its standard error goes to the app's, line by line; a cancel of a call on the worker is its `{"cancel": id}` line and ends that call only. Tests: `tests/cli/test_worker.py` runs two commands over stdio, cancels one, and finds the second backtest of a dataset served by the cache; the app's Rust tests (`cargo test --lib worker` in `apps/desktop/src-tauri`, with `tests/fake_worker.py`) drive a fake worker through out-of-order answers, a stream, a cancel, an exit and a restart, a worker that cannot start and an argv the allow-list refuses, and `VT_REAL_WORKER=1 cargo test --lib worker_real` runs `version` and two backtests through a real worker
  - **A bad line** (not JSON, not UTF-8, not an object, no `id`, an `id` that is not a string of 1 to 128 characters, a `cancel` that is not a string, or a line longer than the limit below) is answered `{"id": null, "envelope": <USAGE error>}` and the worker goes on; a request with a good `id` and a bad `argv`, `stdin` or `stream` is answered `USAGE` with that `id`; an `id` already in use by a call in flight is answered `USAGE` with `id: null`. `stdin` null is an empty input, so no command waits on the app's pipe.
  - **Bounds.** A line is at most `VT_MAX_UPLOAD_MB` as base64, 4/3 of it, plus 1 MB (about 668 MB by default: the body of the largest `data import`), read at most that far and the rest dropped unread by 64 KiB, so no line makes the process hold more than one limit of it. At most 256 calls wait, and the waiting calls hold at most one longest line of requests together (the first to wait is always kept); a request past either is answered at once with `TOO_MANY_CALLS`, `{"limit": "256"}`, with its `id`, and is not kept. What the process holds for requests is so at most `max_jobs` plus one longest lines. Output goes straight to the pipe, so a reader that stops reading stops the calls and does not grow the process.
  - **Standard input and output** are taken for the protocol and replaced, for the process and every child it starts, by `/dev/null` and by standard error: a command's own print, a library's warning and native output reach stderr and never stdout; a child (the `data sql` child, a chat harness) inherits neither the app's input nor its output. stderr carries two lines of the worker's own (its start and its stop) and the commands' notices and logs.
  - **Exit.** At the end of input the app is gone: no order of a call in flight is sent and a running `data sql` is stopped with its child (Spec 27 section 13), the other calls finish and answer, and the worker exits 0. A write to a closed output cancels every call and exits 0. `SIGINT`, `SIGTERM` and `SIGHUP` cancel every call, answer them, and exit 4, within 30 s whatever a call does. Killing the parent closes the pipes, so it is the end of input; a worker that is itself killed leaves a running `data sql` child to its own timeout (10 s by default, at most 300 s).

## 6. Order of work

1. ENG-01 to ENG-04 (done in Rust) -> CLI-00 to CLI-05 -> the commands of section 4.2, group by group.
2. The gateway (D-71) and `src/api/cli.ts` (WEB-00), then page by page (WEB-01).
3. ENG-05 to ENG-10 and their commands; the Risk, Compare and Paper pages (WEB-02).
4. The Tauri app (APP-*): it needs only the CLI and the built web UI.
5. The terminal UI (TUI-*).

## 7. Acceptance

- [x] Every command of section 4.2 has `--help` tested; behaviour tests cover all except the ones that need a vendor network (`data download`, `refresh`, `live`, `quotes`, `sources groups`, `sources symbols`), which have mock-transport tests in `tests/api`.
- [x] Tests list the command tree and fail when a command is missing from this document (`test_every_registered_command_is_in_the_spec`) or from the desktop allow-list (`test_the_allowlist_file_matches_the_registry`).
- [x] Nothing under `web/src`, `apps/tui` or `apps/desktop` calls a REST path other than `/api/v1/cli`.
- [x] `make check-all` runs the Python (with the CLI tests), Rust, web and client tests; `make check` runs the Rust core and Python gates (format, lint, types, tests, `cargo deny`), not the web or client tests.

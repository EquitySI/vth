# Plugin changes by click

The Plugins page of the web app installs, updates, rolls back, pins and removes a **JS plugin**
of the default repository through a two-step API: `prepare` shows and keeps the plan, `apply`
runs exactly that plan. The routes exist only in local mode (`vth serve` without remote mode)
and answer only the page on the machine that runs the server.

Python packages, market profiles and datasets do **not** change by click: the local server checks
no credential, so it cannot tell the person's page from a bot, a worker or a chat turn's harness
calling it. They change from your own terminal:

```text
vth plugins install <id> [--version V]      vth plugins update <id>
vth plugins remove <id>                     vth plugins pin <id> [<version>]
```

## Routes

All paths are under `/api/v1/plugins`.

| Method and path | Body | Answer |
|---|---|---|
| `GET /changes` | none | `vt.plugins.changes.v1`: what this machine offers |
| `POST /changes/prepare` | `{kind, action, name, version?, allow_yanked?}` | `{confirm_id, expires_at, review}` |
| `POST /changes/apply` | `{confirm_id}` | `{job_id}` |
| `GET /changes/jobs/{job_id}` | none | `{state, stage, result, error}` |
| `POST /pin` | `{kind, name, version}` (`version` null unpins) | `{kind, name, pinned, version}` |

- `kind` is `js`. `python`, `source`, `execution`, `connector`, `profile` and `dataset` are
  refused with `not_ui_session`.
- `action` is `install`, `update`, `use` (switch to an installed version: a rollback, no
  download) or `remove`.
- `name` is the plugin id: `<owner>/<name>`, `<owner>.<name>` or a bare `<name>` (the official
  owner's).
- `version` is `latest` (the default) or a version of the catalog; for `use`, an installed
  version. A yanked version needs `allow_yanked: true`. Any other field is `bad_request`.

`prepare` is the dry run of `vth plugins install <id> --version V --dry-run`: it reads the
catalog, reads the version's folder at the head of the repository with git and runs every install
check, and installs nothing. The `review` names the plugin, `from_version` and `to_version`, the
full `commit` the folder was read at, the repository (`source_url`), the manifest, what an update
adds (`widened`: new permissions and `connect` origins), `yanked`, the file count and size.
`runs_code` is always false: a JS plugin runs in the page's sandbox.

`apply` takes the `confirm_id` that `prepare` answered to the same session. Before the job starts it
reads the catalog again and refuses when the repository moved to another commit (`commit_moved`),
when the version became yanked and was not chosen with `allow_yanked` (`yanked_not_allowed`), or,
for `use` and `remove`, when the plugin is no longer at the reviewed version (`state_moved`). The
job runs `vth plugins install` of exactly the reviewed version (an install or update), or
`js-use` or `js-remove`, under the same plugin lock as the terminal; its git read is pinned to the
reviewed commit and folder content. `result` is the `vt.plugins.change.v1` document of an install
or update and the `vt.plugins.js.change.v1` document of `use` or `remove`.

### What a page sends

```http
POST /api/v1/plugins/changes/prepare HTTP/1.1
Host: 127.0.0.1:8000
Origin: http://127.0.0.1:8000
Sec-Fetch-Site: same-origin
X-Requested-By: vth-ui
Content-Type: application/json

{"kind": "js", "action": "install", "name": "equitysi/yahoo-chart", "version": "latest"}
```

The answer of the first `prepare` or `pin` sets the cookie `vth_ui_session` (`HttpOnly`,
`SameSite=Strict`, path `/api/v1/plugins`). The browser sends it back by itself; the `confirm_id`
and the jobs belong to that session.

## The guard

Every `prepare`, `apply` and `pin` is checked in this order. A refusal is `FORBIDDEN` with one
reason, and nothing changes.

| Check | Reason |
|---|---|
| The gateway's `extra["origin"]` is `local` and the caller's address is a loopback address (the page on this machine; never a phone, a tablet or another computer, even when the server answers other host names) | `not_local` |
| The server does not run with a bot's, a scheduler worker's or a harness turn's environment (`VT_BOT_ID`, `VT_BOT_DIR`, `VT_BOT_ORIGIN`), and the call presents no credential (`Authorization`: an export key or a device token) | `not_ui_session` |
| `Origin` is this server's own origin | `bad_origin` |
| `Sec-Fetch-Site: same-origin` | `bad_fetch_site` |
| `X-Requested-By: vth-ui` | `missing_requested_by` |
| `Content-Type: application/json` | `bad_content_type` |
| `apply`: the `confirm_id` is one this server gave (`confirm_unknown`), to this session (`confirm_other_session`, and it is then void), not used (`confirm_used`), and at most 120 seconds old (`confirm_expired`). A restart voids every one. | as named |
| `apply`: the plan still holds | `commit_moved`, `yanked_not_allowed`, `state_moved` |

`GET /changes/jobs/{job_id}` takes the same checks without `Origin` and the content type, and
answers `NOT_FOUND` (`unknown_job`) for a job of another session.

Limits: one change at a time (`BUSY`, `change_running`; the plugin lock is shared with the
terminal), `prepare` 6 a minute, `apply` 10 an hour and `pin` 6 a minute (`RATE_LIMITED`,
`rate_limited`).

The other refusals: `NOT_FOUND` (`unknown_plugin`, `unknown_version`), `INVALID`
(`bad_request`, `pinned` for an update of a pinned plugin without a version, `check_failed` when an
install check fails) and `UNAVAILABLE` (`no_git`, `catalog_unavailable`, `source_unavailable`).

A refusal is the document `{"code", "reason", "message"}` with the HTTP status 403, 404, 422,
429, 409 or 503.

The guard is a guard rail, not a wall: a program on this machine that sends the page's headers is
not told apart from the page. That is why only sandboxed JS plugins change by click.

## What this machine offers

`GET /api/v1/plugins/changes`:

```json
{"schema": "vt.plugins.changes.v1", "local": true, "install_mode": "pip_wheel", "git": "2.43",
 "kinds": {
   "js": {"changes": "click", "reason": null, "message": null},
   "python": {"changes": "terminal", "reason": "not_ui_session", "message": "..."},
   "profile": {"changes": "terminal", "reason": "not_ui_session", "message": "..."},
   "dataset": {"changes": "terminal", "reason": "not_ui_session", "message": "..."}},
 "confirm_seconds": 120, "limits": {"prepare_per_minute": 6, "apply_per_hour": 10}}
```

- `local` is false for a caller that is not the page on this machine: the page then shows no
  change control.
- `js.changes` is `none` with `no_git` when git 2.43 or newer is missing.
- `python.changes` is `none` with `frozen_bundle` in the desktop bundle (it cannot run pip) and
  `by_hand` with `windows_python` on Windows.

## The audit line

Every `prepare`, `apply` and `pin` call appends one JSON line to
`~/.vector-trading/plugins/audit.jsonl` (`~` is `HOME`): `time`, `step`, `action`, `kind`,
`name`, `from`, `to`, `commit`, `source_url`, `origin` (`local`, `lan` or `remote`), `session`
(the first 16 hex characters of the SHA-256 of the session id), `result` (`prepared`, `changed`,
`unchanged`, `failed`, `refused`) and `reason`. The line of an `apply` is written when its job
ends. No secret, no cookie, no `confirm_id` and no file content is written. The file is rotated
to `audit.jsonl.1` at 5 MiB.

## What leaves the machine

The same requests as `vth plugins install`: an HTTPS GET of the catalog from
`raw.githubusercontent.com` (at most one a minute) and git over HTTPS to `github.com` for the
version's folder and the head commit. Nothing else.

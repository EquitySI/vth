# Plugin changes by click

The Plugins page of the web app installs, updates, pins and removes the items of the default
repository through a two-step API: `prepare` shows and keeps the plan, `apply` runs exactly that
plan. The routes exist only in local mode (`vth serve` without remote mode) and answer only the
page on the machine that runs the server.

- A **JS plugin** (it runs in the page's sandbox) changes from the local page; a rollback (`use`)
  too.
- A **Python package**, a **market profile** or a **dataset** changes only from a **paired page**:
  the server shows a code on the terminal that runs `vth serve`, and you type it into the page
  (see [Pairing the page](#pairing-the-page)). A page that is not paired is refused with
  `not_ui_session`. When the server cannot show a code (it runs in the background, in the
  desktop app or on Windows), these items change from your own terminal, as before:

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
| `GET /changes/jobs/{job_id}` | none | `{state, stage, percent, log, cancel, download, result, error}` |
| `POST /pin` | `{kind, name, version}` (`version` null unpins) | `{kind, name, pinned, version}` |
| `POST /session/pair` | `{}` | `{pairing: "terminal", expires_at}`; the code is on the terminal |
| `POST /session/confirm` | `{code}` | `{paired: true, expires_at, can_pair}` and a new cookie |

- `kind` is `js`, `python` (any package kind), `source`, `execution`, `connector`, `harness`, `profile`,
  `execution-profile` or `dataset`. Every kind but `js` needs a paired page (`not_ui_session`).
- `action` is `install`, `update`, `use` (a JS plugin only: switch to an installed version, a
  rollback, no download) or `remove`. A package, profile or dataset rolls back by an `install`
  of an older version.
- `name` is the plugin id: `<owner>/<name>`, `<owner>.<name>` or a bare `<name>` (the official
  owner's).
- `version` is `latest` (the default) or a version of the catalog; for `use`, an installed
  version. A yanked version needs `allow_yanked: true`. Any other field is `bad_request`.

`prepare` is the dry run of `vth plugins install <id> --version V --dry-run`: it reads the catalog,
reads the files of the version with git, at the commit of its release (at the head of the repository
when the catalog names no commit), runs every install check and installs nothing. The `review` names
the plugin, `from_version` and `to_version`, the full `commit` the files were read at, the
repository (`source_url`), the manifest, what the version adds (`widened` and `compared`, below),
`yanked`, the file count and size. `runs_code` is false for a JS plugin (it runs
in the page's sandbox), a profile and a dataset, and true for a Python package. For a package,
profile or dataset, `manifest` is the dry run's (`[tool.vth]`, the profile's `market_id`, the
dataset's `hosts`), and `files` and `size_bytes` are 0.

The `manifest` of a profile also has `path`, the full path of the one file it writes, and `text`, all
that is written there: `apply` writes those bytes. A profile whose text would be over 20 000 bytes is
refused. The `manifest` of a dataset also has `recipe` (`requests`, each with its `source`, `market`,
`interval`, `symbols` or `group`, and `start`; `hosts`; and `limits`, the most requests and symbols of a
recipe) and `symbols`, how many symbols the requests list. `symbols` is `null` when a request names a
group: the review asks no data vendor, so a group is counted when the recipe runs. `requests` is still
the number of requests.

The `manifest` of a chat harness also has `harness`: `programs`, the programs that the plugin starts on this
machine with your rights; `environment`, the variables it sets for them; `settings`, the one settings
file of the program that is read (`folder` and `file`, below your home) with its `fields`; and `models_file`, the
file where the program keeps its own list of models, in the same form. Each of the two is absent when it is not
read. `sends` says what that program sends and to whom. A page must show these before the yes.

`widened` names the permissions, hosts (the `connect` origins of a JS plugin) and credentials that the
new version asks for and the installed one does not. An update, or a way back, that adds nothing has
empty lists; a first install lists all of them. For a package or a dataset, the manifest of the
installed version is the copy that vth keeps with it, taken only when its version and commit are
those that are installed: the package is not imported and nothing more is downloaded. When it cannot
be read (a version installed before vth kept it, or changed with another tool), `compared` is false
and `widened` lists all that the new version asks for, which does not mean that it is new. In every
other review `compared` is true.

For a chat harness `widened` also has four fields. For every other kind the three lists are empty and `sends`
is `null`; an older server does not send them at all, so a missing list means "not compared", not "nothing new".

| Field | What it names |
|---|---|
| `programs` | each program that the installed version does not start |
| `environment` | the name of each variable that the installed version does not set for its program; its value is not compared |
| `reads` | each file with its field, such as `~/.codex/config.toml: model`, of `settings` and of `models_file`; a field that moves to another file is new |
| `sends` | `{"old", "new"}` when the two versions say something else on what is sent, else `null`; `old` is `null` when `compared` is false |

An update that has anything in `widened` needs the person's second yes: a box of its own on the page,
`--accept-changes` on the terminal
([Update, roll back and remove](../cli/14_plugins.md#3-update-roll-back-and-remove)).

The review of a `remove` also has `stops`, what stops working on this machine, by name:
`[{"kind", "name"}]`, sorted by kind, then name, at most 50. `kind` is `tab` (a page, by its title),
`connector`, `source`, `execution` or `harness` (each one that a package adds), `market` (the `market_id` of a
profile) or `dataset`. A package is not imported for it, so one that does not load is named too. The
list is empty when nothing is found, and the removal goes on. Any other review has no `stops`.

`stops` also names what uses the plugin, the list that `vth plugins remove` shows. `kind` is then
`account` (`<connector>:<account>`), `profile` (a market profile that extends it), `download` (a
dataset downloaded from it), `follow` (a followed dataset), `alpha` or `strategy` (one that names it),
`bot` (a bot command) or `schedule`. For a chat harness it is also `agent` (a bot that chats with it),
`chat` (a chat, by its title) or `default` (it is the saved chat default). `unread` names a place that could not be read, such as a locked
store: what is in it may use the plugin too. The names hold no account number, key or path. A client
skips a kind that it does not know. For a package that does not load, the accounts are found by the
names that vth keeps, so `stops` can name an account that `accounts` cannot.

The review of a package's `remove` also has `accounts`: the connector accounts (`<connector>:<account>`)
that become unavailable, the ones `vth plugins remove` names. Their stored credentials stay until
`vth connectors remove <account>`. A connector package that does not load cannot say which accounts it
serves: `accounts` is then empty and `accounts_error` says why. Any other review has neither field.

`apply` takes the `confirm_id` that `prepare` answered to the same session. Before the job starts it
reads the catalog again and refuses when the catalog line of the version (its commit, its folder and
its yank flag) is not the reviewed one (`commit_moved`), when the version became yanked and was not
chosen with `allow_yanked` (`yanked_not_allowed`), or, for `use` and `remove`, when the plugin is no
longer at the reviewed version (`state_moved`). A later commit of the repository does not void the
review of a version with a commit. For a version without one (a JS plugin, a profile or a dataset of
a version 1 or 2 catalog) the head of the repository must still be the reviewed commit
(`commit_moved`). A package, profile or dataset is also refused when the session's pairing ended
(`not_ui_session`). The job runs `vth plugins install` of exactly the reviewed version (an install
or update), or `js-use` or `js-remove` (a package, profile or dataset: the same functions as `vth
plugins install` and `remove`, on the reviewed catalog line), under the same plugin lock as the
terminal; its git read is pinned to the reviewed commit and folder content. `result` is the
`vt.plugins.change.v1` document of an install or update and the `vt.plugins.js.change.v1` document
of `use` or `remove`.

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

The answer of the first `prepare`, `pin` or `session/pair` sets the cookie `vth_ui_session`
(`HttpOnly`, `SameSite=Strict`, path `/api/v1/plugins`). The browser sends it back by itself; the
`confirm_id` and the jobs belong to that session. A pairing replaces it (below).

## Pairing the page

A Python package runs code with your rights, and a profile or a dataset changes what your
backtests read, so the server must know that **you** clicked, not a program on this machine. Any
program here can send the page's headers; what it cannot do is read the terminal you started
`vth serve` in. So:

1. The page calls `POST /api/v1/plugins/session/pair` with `{}`. The server writes a one-time code
   to **its own controlling terminal** (`/dev/tty`; never the answer, stdout, stderr, a log or a
   file):

   ```text
   vth: the Plugins page at http://127.0.0.1:8000 asks to change Python packages, market profiles and datasets.
   vth: if you clicked it just now, type this code there: 7KQ2-M9XD (valid 2 minutes).
   vth: if you did not, type it nowhere.
   ```

2. You type the code into the page, which calls `POST /api/v1/plugins/session/confirm` with
   `{"code": "7KQ2-M9XD"}` (case, spaces and the dash do not matter).
3. The answer sets a **new** `vth_ui_session` cookie (`HttpOnly`, `SameSite=Strict`, path
   `/api/v1/plugins`, `Max-Age=900`): the old session id and its `confirm_id`s are void. This
   new session may change packages, profiles and datasets for **15 minutes**, then the page
   pairs again.

The code and the session live in the server's memory only, the code and the granted session as
SHA-256 digests: nothing is written to a file or put in an environment, so no child process (a
bot, a scheduler worker, a harness turn) receives them, and a restart voids every pairing. A code
is valid for 120 seconds, for the session that asked, once; five wrong codes void it.

The server offers pairing only when it can show the code to a person: it runs with no bot
environment (`VT_BOT_ID`, `VT_BOT_DIR`, `VT_BOT_ORIGIN`) and **leads the foreground process group
of its controlling terminal**, the same check as a `vth plugins install` typed on a terminal.
`vth serve &`, `nohup`, `--reload`, a `vth serve` started by another program (such as
`uv run`), the desktop app's server and Windows cannot pair: `session/pair` answers
`UNAVAILABLE` `no_terminal` and those items stay terminal-only.

| Refusal of `session/pair` or `session/confirm` | Reason |
|---|---|
| The server cannot show a code | `UNAVAILABLE` `no_terminal` |
| Another session's code is waiting (one at a time; your own session may ask again) | `BUSY` `pairing_pending` |
| More than 3 `pair` or 10 `confirm` calls a minute | `RATE_LIMITED` `rate_limited` |
| This session asked for no code, or it was used | `code_unknown` |
| The code is older than 120 seconds | `code_expired` |
| A wrong code (the fifth one voids it: `code_void`) | `code_wrong` |

Both calls take the guard below (`not_local`, `not_ui_session`, `bad_origin`, ...) first.

## The guard

Every `prepare`, `apply` and `pin` is checked in this order. A refusal is `FORBIDDEN` with one
reason, and nothing changes.

| Check | Reason |
|---|---|
| The gateway's `extra["origin"]` is `local` and the caller's address is a loopback address (the page on this machine; never a phone, a tablet or another computer, even when the server answers other host names) | `not_local` |
| The server does not run with a bot's, a scheduler worker's or a harness turn's environment (`VT_BOT_ID`, `VT_BOT_DIR`, `VT_BOT_ORIGIN`), and the call presents no credential (`Authorization`: an export key or a device token) | `not_ui_session` |
| A package, profile or dataset (`prepare`, `apply`, `pin`): the session cookie is a paired one and its 15 minutes have not ended | `not_ui_session` |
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

`download` of a job is `null`, except for the install or update of a dataset: then it has the counts
of the download, which the page shows over its bar.

| Key | Meaning |
|---|---|
| `requests_done`, `requests_total` | the requests to the data vendor that ended, and all of them; `null` until the download starts |
| `rows` | the bars received so far; once it ended, the rows of the dataset |
| `symbol` | the symbol that is asked for now, or `null` |
| `symbols`, `skipped` | once it ended: the symbols of the dataset, and those the vendor had no bars of; `null` before |

A cancel stops a download at its next request and keeps nothing of it. Once the dataset is written,
a cancel is too late.

The other refusals: `NOT_FOUND` (`unknown_plugin`, `unknown_version`), `INVALID`
(`bad_request`, `pinned` for an update of a pinned plugin without a version, `check_failed` when an
install check fails) and `UNAVAILABLE` (`no_git`, `catalog_unavailable`, `source_unavailable`).

A refusal is the document `{"code", "reason", "message"}` with the HTTP status 403, 404, 422,
429, 409 or 503.

The headers are a guard rail, not a wall: a program on this machine that sends the page's headers
is not told apart from the page. That is enough for a JS plugin, which runs in the page's sandbox;
a package, a profile or a dataset also needs the pairing, which such a program cannot complete.

### Who can do what

| Caller | What it can do | What stops it |
|---|---|---|
| A bot, a scheduler worker or a harness turn calling with its token (`Authorization`) | nothing | `not_ui_session` for any call with a credential |
| A server started with a bot's environment | nothing | `not_ui_session`, and it never offers a pairing |
| A program on this machine that forges the page's headers | change a JS plugin (as before); ask for a code | the code goes to your terminal, which it cannot read; five guesses void it; its own session is never paired |
| A scheduled harness (started in a new session) | nothing more | it has no terminal: it can neither see a code nor pass the pairing check |
| A JS plugin in the sandbox frame | nothing | its origin is opaque (`Origin: null`, cross-site): the origin guard or `bad_origin` |
| A page of another origin, even another port of `127.0.0.1` (which receives the strict cookie) | nothing | `Origin` and `Sec-Fetch-Site` |
| A session id from before the pairing (seen, or planted by another port) | what any unpaired page can | the pairing rotates the id |
| A paired cookie after 15 minutes, after a restart, or a code used twice | nothing | the grant ends, memory is gone, a code is single use |

Not covered (as for any command you type): a program that runs as you and reads another
program's memory or files (the browser's cookie store, a terminal multiplexer's screen, a process
it may trace), or that runs `vth serve` under a terminal it controls; it can equally type
`vth plugins install` into a terminal it controls. Nothing here gives it more than the terminal
path does.

## The catalog listing

`GET /api/v1/plugins/catalog?kind=<kind>` answers `vt.plugins.catalog.v1`, the catalog's items
next to what is installed; it changes nothing and needs no pairing. `kind` is one of the seven
plugin kinds, `profile`, `connector`, `dataset`, `execution`, `page`, `harness` or `execution-profile`, or `all`; the former names
still work: `js` (the default, the same as `page`), `source` (the data source packages alone) and
`python` (every package). Any other value is `INVALID` (422).

Each entry keeps `kind`, the catalog kind the page has always read (`js`, `source`, `execution`,
`connector`, `profile`, `dataset`, `harness` or `execution-profile`), and adds `plugin_kind`, one of the seven kinds: a `js` entry
is a `page`, and a `source` package and a dataset recipe are both a `dataset`. `wheels` is always
an empty list: every package is built from its source. The core reads a version 1 and a version
2 catalog alike ([Spec 41](../../specs/41_EXTENSION_INTERFACES.md) §15.6), so the listing is the
same for both. Each version has `released_at`, when it was released (UTC, `YYYY-MM-DDTHH:MM:SSZ`), or
`null` when the repository does not say.

`left_out` is how many plugins of the catalog are of a kind that this vth does not know: they are not in
`entries`, and an update of vth would show them. A document without the field means 0.

## What this machine offers

`GET /api/v1/plugins/changes`:

```json
{"schema": "vt.plugins.changes.v1", "local": true, "install_mode": "pip_wheel", "git": "2.43",
 "kinds": {
   "js": {"changes": "click", "reason": null, "message": null},
   "python": {"changes": "pair", "reason": "not_ui_session", "message": "..."},
   "profile": {"changes": "pair", "reason": "not_ui_session", "message": "..."},
   "dataset": {"changes": "pair", "reason": "not_ui_session", "message": "..."}},
 "ui_session": {"paired": false, "expires_at": null, "can_pair": true},
 "confirm_seconds": 120, "limits": {"prepare_per_minute": 6, "apply_per_hour": 10}}
```

- `python`, `profile` and `dataset` say `click` for a paired page, `pair` when this server can
  show a code, else `terminal` with `no_terminal`. `ui_session` is the calling page's pairing:
  `expires_at` is when its 15 minutes end.

- `local` is false for a caller that is not the page on this machine: the page then shows no
  change control.
- `js.changes` is `none` with `no_git` when git 2.43 or newer is missing.
- `python.changes` is `none` with `frozen_bundle` in the desktop bundle (it cannot run pip) and
  `by_hand` with `windows_python` on Windows.

## The audit line

Every `prepare`, `apply`, `pin`, `session/pair` and `session/confirm` call appends one JSON line
to
`~/.vector-trading/plugins/audit.jsonl` (`~` is `HOME`): `time`, `step`, `action`, `kind`,
`name`, `from`, `to`, `commit`, `source_url`, `origin` (`local`, `lan` or `remote`), `session`
(the first 16 hex characters of the SHA-256 of the session id), `result` (`prepared`, `changed`,
`unchanged`, `failed`, `refused`) and `reason`. The line of an `apply` is written when its job
ends. A pairing writes `step` `session` with `action` `pair` (`prepared` when a code was shown)
or `confirm` (`changed` when the page was paired). No secret, no cookie, no code, no `confirm_id`
and no file content is written. The file is rotated
to `audit.jsonl.1` at 5 MiB.

## What leaves the machine

The same requests as `vth plugins install` of the same item; pairing sends nothing. An HTTPS GET of
the catalog and one of its `releases.json` from `raw.githubusercontent.com` (each at most once a
minute) and git over HTTPS to
`github.com` for the files of the version and, when the catalog names no commit, the head commit; a
dataset's download job to the hosts its recipe lists, which the review shows. The git session of an
install or an update also reads the `README.md` of the plugin and at most 12 pictures it names, from
the same commit; they are kept, so the page of an installed version asks no host. Nothing else.

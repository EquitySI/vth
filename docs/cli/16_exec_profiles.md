# 16. Execution profiles: `vth exec profiles`

Sources: [Spec 44](../../specs/44_EXECUTION_PROFILES.md) (the file, its versions and these commands).
Conventions (envelope, streams, exit codes) are in [01_conventions.md](01_conventions.md); the JSON fields
are in [07_json_schemas.md](07_json_schemas.md) §4.45a and §4.45b. To write and publish one, read
[An execution profile as a plugin](../extending/execution-profile.md).

An **execution profile** is one file that says how an order is worked: the algorithm, the timing, the price,
the sizes and the age of the data. It is not a market profile (`vth profiles`, `--profile`), which describes
the fees, lots and hours of a market.

**These commands send and plan no order.** `vth exec run` follows a profile that you name for one order or pick for the
account ([13_exec.md](13_exec.md) section 12). A live session and `vth live run` follow the one of the account or of the
strategy version on it ([15_live_session.md](15_live_session.md) section 2.1, [12_live.md](12_live.md) section 4a).

```text
vth exec profiles list
vth exec profiles show <id>[@<version>]
vth exec profiles check <file>|-
vth exec profiles save <file>|-                      # your own terminal only
vth exec profiles remove <id>[@<version>] [--yes]    # your own terminal only
vth exec profiles use <connector>:<account>                              # what the account follows
vth exec profiles use <connector>:<account> <id>[@<version>]|none        # your own terminal only
```

| Command | JSON |
|---|---|
| `list` | `vt.exec.profiles.list.v1` |
| `show`, `check`, `save`, `remove` | `vt.exec.profile.v1` |
| `use` | `vt.exec.profiles.choice.v1` |

## 1. Look at one

```text
$ vth exec profiles show equitysi/futures-even@1.0.0
execution profile  equitysi/futures-even
version            1.0.0
title              Futures, even slices
...
Field                     Kind  Rule
algorithm                 hard  The algorithm twap, major version 2, works the order without options.
timing.window             aim   The order is planned over 10 minutes of trading time.
timing.pace               aim   One slice every 1 minute, so 10 slices in the whole window.
...
hard: a run never breaks it. aim: a run follows it when the market allows.
```

* The id is `<owner>/<name>`. The name alone is enough when one owner has it here.
* Without a version it is the one the plugin is pinned at, else the highest that is no pre-release, else the highest.
* **Hard or aim** comes from vth, not from the file. No file can make a hard rule softer.
* `--json` also has `file`, every field as it is written.

## 2. Check and save your own

`check` reads a file and shows the same table. It stores nothing. `save` stores the file as `local/<id>`.

```text
$ vth exec profiles check my-profile.yaml
Error [EXEC_PROFILE_INVALID]: timing.at_end: it is missing. Allowed: last-order, cancel or leave.
```

* **Nothing is filled in.** A field that is missing, unknown, written twice or out of its range refuses the file,
  and so do two fields that contradict each other. `details` has the `field` and what is `allowed`.
* **A stored version never changes.** The same content again is `unchanged`. Other content needs a new `version` in
  the file, and is stored beside the old one:

  ```text
  Error [EXEC_PROFILE_INVALID]: version: local/futures-even 1.0.0 is stored with other content, and a stored
  version never changes. Allowed: a new version beside it.
  ```

* The owner `local` is yours. No plugin can have it.
* A file has at most 128,000 bytes.

## 3. The versions on this computer

```text
$ vth exec profiles list
Execution profile   Version  Title                 Source  State
local/futures-even  1.1.0    Futures, even slices  own     ok
local/futures-even  1.0.0    -                     own     cannot be used
```

* `source` is `own`, `catalog`, `git` (an address you typed) or `folder`.
* The files are in `execution-profiles/<owner>/<name>/` of the home, each with a record of its SHA-256.
* **`cannot be used`**: the file was changed or is gone since it was stored. It is refused, and no other version takes its
  place. The warning on stderr says why. Store the same content again, or remove the version.

## 4. Remove

`remove <id>@<version>` removes one version, `remove <id>` all of them. Before it does, it names the accounts that
picked what goes, and asks once: their next order is then refused, never worked in another way. `--yes` shows
the list and goes on. Without a terminal to ask on and without `--yes` nothing is removed. One that no account picked goes
without a question. A strategy version that an assignment gave the profile is not named here; `vth plugins remove`
names it before it asks.

`vth plugins remove <id>` removes all versions of a plugin in the same way ([14_plugins.md](14_plugins.md) section 3).

## 5. What an account follows

```text
$ vth exec profiles use binance-demo:main local/careful
account            binance-demo:main
execution profile  local/careful@1.0.0
sha256             ...
picked             2026-07-01T09:00:00Z
```

* Every `vth exec run` on the account follows it, unless the order names another one or `none`.
* **The version and its content are fixed.** An update of a plugin changes nothing: `newer here` names the newer version,
  and you pick again when you want it. A version that was removed and stored again with other content is
  `EXEC_PROFILE_INVALID` until you pick again; with the same content it is taken.
* A profile whose algorithm is not installed or follows no execution profile is refused, and the earlier choice stays.
* `none` takes the choice away.
* Without a profile the command only reads. When the choice cannot be used now, `problem` has the code and the text, and the
  next order is refused with it. All is null when none was picked.
* A live session and `vth live run` of the account follow it too, and so does every strategy version on it that
  has no profile of its own. With `vth strategies assign ... --execution-profile <id>[@<version>]|none` the version
  gets one: it counts before that of the account for the orders of that version, never for `vth exec run`.

## 6. From the catalog

```text
vth plugins catalog --kind execution-profile
vth plugins entry equitysi/futures-even
vth plugins install equitysi/futures-even
```

`entry` shows the rules before you install: with `--json`, the key `execution_profile`. An update stores one more
version and changes no choice of yours. `vth plugins pin <id> <version>` keeps the plugin at one.

## 7. Who may

| Command | A person at the PC | A bot | A paired device |
|---|---|---|---|
| `list`, `show` | yes | yes | yes |
| `check` | a path or `-` | `-` only | `-` only, at most 128,000 bytes |
| `use <account>` | yes | yes | yes |
| `use <account> <id>\|none`, `save`, `remove` | typed on their own terminal | no | no |

A program that starts vth is treated like a bot here: it passes the text on standard input, so it cannot make vth read
a file by its path. Windows has no terminal check, so `save`, `remove` and a pick are refused there, as changes of
plugins are ([14_plugins.md](14_plugins.md) section 6).

## 8. Errors

| Code | When | Exit code |
|---|---|---|
| `EXEC_PROFILE_INVALID` | the file breaks a rule, a stored version has other content, or a stored file was changed | 1 |
| `EXEC_PROFILE_MISSING` | the execution profile to pick, or its version, is not on this computer | 1 |
| `EXEC_PROFILE_BAR` | no bar of the strategy closes while trading time of the profile is left, at `strategies assign`, `live start` and `live run` | 1 |
| `EXEC_PROFILE_ALGO` | the algorithm of the one to pick is not installed, has another major version or follows no execution profile | 1 |
| `CONFIG_ERROR` | no such execution profile, a name that two owners have, a path from a caller that may not name one, a change that nobody typed | 1 |

After a no at the question the command ends with exit code 4, and nothing was removed.

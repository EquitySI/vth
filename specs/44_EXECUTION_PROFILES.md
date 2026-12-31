# Spec 44: Execution Profiles

| | |
|---|---|
| **Status** | Ready. Built: the file, its versions, the plugin kind and `vth exec profiles` (FINAL-7610). No order follows an execution profile yet: the choice for an account or a strategy, and the run by its rules, come with FINAL-7612 |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/execution/profiles/` (`document.py`, `read.py`, `model.py`, `words.py`, `store.py`), `vector_trading/extensions/execution_profile_file.py`, `vector_trading/services/plugin_exec_profiles.py`, `vector_trading/cli/commands/exec_profiles.py` |
| **Decision** | [D-158](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| **Amends** | [Spec 30](30_MOBILE_REMOTE.md) sections 3.9, 4.1 and 4.2 and [Spec 31](31_BOT_MODE.md) sections 5.2 and 5.3: what a paired device and a bot may ask (section 7.1) |
| **Related** | [35 Execution model](35_EXECUTION_MODEL.md), [37 Plugin packages](37_PLUGIN_PACKAGES.md), [41 Extension interfaces](41_EXTENSION_INTERFACES.md) sections 1.1, 15.6 and 17.3, [43 Logic proof](43_LOGIC_PROOF.md) section 3.21, [docs/cli/16](../docs/cli/16_exec_profiles.md), [docs/extending](../docs/extending/execution-profile.md) |

---

## 1. Purpose

An **execution profile** is one file that says how an order is worked: the algorithm, the timing, the
behaviour of the price, the sizes and the age of the data. A person can read it, install it, write
one and compare two versions.

The name is always written in full. Two other things have a similar name and are not this one:

| Name | What it is |
|---|---|
| **market profile** | the fees, lots and hours of a market ([Spec 07](07_MARKET_PROFILES.md)): `vth profiles`, `--profile` |
| the field `profile` of `vt.exec.run.v1` | the shape of the slices of one run: `touch`, `uniform` or `volume` ([Spec 35](35_EXECUTION_MODEL.md)) |

The option that names an execution profile is `--execution-profile`.

## 2. The file

`execution-profile.yaml`, schema `vt.exec.profile.v1`:

```yaml
schema: vt.exec.profile.v1
id: futures-even
version: 1.0.0
title: Futures, even slices
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours:
    timezone: Asia/Ho_Chi_Minh
    days: [mon, tue, wed, thu, fri]
    sessions: ["09:00-11:30", "13:00-14:30"]
  window: 10m
  pace: 1m
  latest_end: {after: 14m, before_close: 5m}
  pauses: none
  at_end: last-order
  last_order_before: 1m
price: {first: passive, rest_for: 20s, cross_when_behind: 1}
size: {largest_slice: {share_of_order: 0.2, value: none}, volume_share: none}
data: {max_quote_age: 3s}
```

**The kind of a rule.** A rule is `hard`, which a run never breaks, or an `aim`, which a run follows when
the market allows. The schema fixes the kind (`model.KIND_OF`). A file cannot change it, and it is shown
wherever a rule is shown.

| Field | Values | Kind |
|---|---|---|
| `algorithm` | `name`, `version` (its major version as text) and `options` | hard |
| `timing.hours` | `always`, or `timezone`, `days` and `sessions` inside one day | hard |
| `timing.window` | the trading time from the decision in which the order is planned | aim |
| `timing.pace` | the time between two slices | aim |
| `timing.latest_end` | `after`, the longest run in trading time, and `before_close`, the time before the last close of the day; the earlier one counts | hard |
| `timing.pauses` | `none`, or times of the day inside the sessions | hard |
| `timing.at_end` | `last-order`, `cancel` or `leave` | hard |
| `timing.last_order_before` | the time kept for the last order; `none` unless `at_end` is `last-order` | aim |
| `price.first` | `passive` or `cross` | aim |
| `price.rest_for` | how long a passive order rests; `none` with `cross` | aim |
| `price.cross_when_behind` | the number of slices behind the pace; `none` | aim |
| `size.largest_slice` | `share_of_order`, and `value` in the currency of the caps or `none` | hard |
| `size.volume_share` | `none`, or `share` and the time `over` which it is measured | hard |
| `data.max_quote_age` | the oldest quote on which an order goes out | hard |

**The hours are in the file itself.** It names no market profile: a second file would change a published
one. The file knows no holidays; without a fresh quote nothing is sent.

## 3. What a field may be

**Every field is written.** `none` is a value; an empty value and `null` are not `none`. A missing field, a
field that is none, one written twice (each at any depth), or a value outside its range refuses the file with
`EXEC_PROFILE_INVALID`. The message and `details` have the `field` and what is `allowed`. Nothing is filled in.

| Value | Allowed |
|---|---|
| `id` | the name of a plugin: lower-case letters, digits and hyphens |
| `version` | three numbers with an optional pre-release, as every plugin version |
| `title`, `summary` | one line of 1 to 60, and of 1 to 200 characters |
| `algorithm.version` | text in quotes, such as `"2"` |
| `algorithm.options` | at most 50 options; each a plain number or a line of text of at most 200 characters. Whether the algorithm knows them is checked when an order uses it |
| a time | a whole number and `s`, `m` or `h`, such as `90s`; more than 0 |
| `timing.window` | at most `24h` |
| `timing.pace` | `5s` to `6h` |
| window and pace together | at most 1,000 slices; the last one may be shorter |
| `days` | different days out of `mon` to `sun` |
| `sessions`, `pauses` | times such as `"09:00-11:30"`, from `00:00` to `24:00` |
| `price.cross_when_behind` | 1 to 1,000 |
| a share | a plain decimal above 0 and at most 1, with at most 12 decimal places |
| `size.largest_slice.value` | a plain decimal above 0 |
| `size.volume_share.over` | `1m` or more: the volume is counted in bars of a minute |
| `data.max_quote_age` | more than 0 and at most `5s`, also `0.5s`, to a thousandth of a second |

**The file is data.** It is read as nodes of a safe loader, so no value is made by YAML: an alias, an anchor, a
tag, a merge key and a second document are refused, and what YAML reads as something else than text (`yes`,
`2026-01-01`, `1e-1` where a number is asked) is refused with the field. A share and a value are exact decimals.
The file has at most 128,000 bytes and 8 levels. It holds no code, no host, no program and no credential.

## 4. A file holds together

Refused with `EXEC_PROFILE_INVALID`:

| Contradiction | Field that is named |
|---|---|
| the pace is longer than the window | `timing.pace` |
| the window and the time for the last order are longer than `after` | `timing.latest_end.after` |
| a passive order rests longer than the pace | `price.rest_for` |
| all slices together cannot reach the order: `share_of_order` times the number of slices is below 1, in exact decimals | `size.largest_slice.share_of_order` |
| a session over midnight or without length, two that overlap | `timing.hours.sessions` |
| a pause that is not inside one session, two that overlap | `timing.pauses` |
| `always` without `after`, with `before_close`, or with a pause | `timing.latest_end.after`, `timing.latest_end.before_close`, `timing.pauses` |
| `last-order` without its time, or a time without `last-order` | `timing.last_order_before` |
| `passive` without `rest_for`, or `cross` with it | `price.rest_for` |

Two sessions may touch. With sessions both `after` and `before_close` may be `none`: the run ends with the last
session of the day.

## 5. The rules in words

`words.rules` gives one row for each field of section 2, in that order: `{field, kind, text}`, where `text` is
one sentence with the values of the file. `words.document` gives `{file, rules}`: `file` has the values as they are
written, a decimal as text and a whole number as a number. `vth exec profiles show`, `check` and `save` and the page
of a plugin (section 8) show the same two.

## 6. The versions on this computer

```text
<home>/execution-profiles/<owner>/<name>/<version>.yaml     the file, byte for byte
                                         <version>.json     the record: source, commit, SHA-256, time
                                         pin.json           the version a plugin is pinned at
```

* **A stored version never changes** (EXP-R11). The same version with the same content changes nothing; with other
  content it is refused, from every way in. A new version stands beside the old ones.
* **A version is stored once it has its record.** The file is written first, then the record, each in one step under
  one lock for all processes. A crash leaves the old state or the new one.
* **A changed file is not used** (EXP-R1). Each use reads the file again and compares its SHA-256 with the
  record. One that is missing, was changed or breaks section 3 or 4 is refused, and no other version or profile takes its
  place. `list` still works and says which one it is. Storing the same content again repairs it.
* **Owners.** An own execution profile has the owner `local`, which no plugin can have. Owner, name and version are
  checked before they become a path, and no link inside the folder is followed.
* **Which version is meant** when none is named: the one a plugin is pinned at, else the highest that is no
  pre-release, else the highest. That is for a person who looks; a choice for an order names its version.
* After a removal the same number may be stored again.

## 7. Commands and the plugin kind

| Command | What it does |
|---|---|
| `vth exec profiles list` | every stored version, and what is wrong with one that cannot be used (`vt.exec.profiles.list.v1`) |
| `vth exec profiles show <id>[@<version>]` | every rule with its kind and one sentence (`vt.exec.profile.v1`) |
| `vth exec profiles check <file>` | the same for a file; nothing is stored |
| `vth exec profiles save <file>` | stores it as `local/<id>` |
| `vth exec profiles remove <id>[@<version>]` | removes one version, or all of them |

### 7.1 Who may

A person at the PC may use each of them. `save` and `remove` run only when they are typed on a
person's own terminal, as a change of a plugin does ([Spec 37](37_PLUGIN_PACKAGES.md) section 5). A bot and a paired
device may use `list`, `show` and `check`. They, and every program, give `check` the text on standard input (`-`): only a
person's own command reads a path. A paired device sends at most 128,000 bytes of text.

| Command | The scopes `mobile` and `operator` | A bot with `platform_access: "read"`, the Father |
|---|---|---|
| `exec profiles list` | no argument, no option | yes |
| `exec profiles show` | one argument, `<id>[@<version>]` | yes |
| `exec profiles check` | one argument, `-`, with the text in `stdin`; it is the third row that takes and needs a `stdin`, beside `bots soul set` and `bots schedules add` | yes |
| `exec profiles save`, `exec profiles remove` | refused | refused |

### 7.2 The plugin kind

The kind is `execution-profile`: the folder `execution-profile/<owner>/<name>/`, the file
`src/execution-profile.yaml` and nothing beside it, the check `--type execution-profile`, and a line in a catalog of
version 4. The `id` of the file is the name of the entry, and its `version` that of the release.
`vth plugins install`, `update`, `pin` and `remove` work as for a market profile: one file is read at the full commit of the
release, its hash is recorded, no code runs and no restart is needed.

* An update adds a version. It changes no choice of an account or a strategy.
* A pinned plugin goes only to a version that is named, and stays pinned there.
* `vth plugins remove` removes every version of the plugin.

**What a removal says.** Both removals name the accounts and strategies that use the execution profile and ask before
they go on. The next order of each is then refused, never worked in another way. `store.uses` is the one place that
answers who uses it. Nothing can choose one before FINAL-7612, so it answers that nothing does.

**The starter plugins** `equitysi/futures-even`, `equitysi/thin-market` and `equitysi/crypto-around-the-clock` are in the
group `execution` ([Spec 37](37_PLUGIN_PACKAGES.md) section 16.1).

## 8. The page of a version

`vt.plugins.entry.v1` ([Spec 41](41_EXTENSION_INTERFACES.md) section 15.6) has the key `execution_profile`:

```json
{"execution_profile": {"file": {"schema": "vt.exec.profile.v1", "id": "futures-even", "...": "..."},
                       "rules": [{"field": "timing.window", "kind": "aim", "text": "The order is planned over 10 minutes of trading time."}]}}
```

* It is null for every other kind, and when the file is missing, is larger than 128,000 bytes, breaks section 3 or 4 or
  cannot be read now. The rest of the document still answers.
* The file is read at the commit of the version, with one request to the host of the catalog. An installed version
  answers from what is stored here and asks no host.
* When the README of another version is shown, the key stays that of the version asked for, or is null.
* `needs` is empty in every field. The line of the catalog holds no copy of the file.

## 9. Acceptance checklist

- [x] The file of section 2 without `at_end` is refused with `timing.at_end` and what is allowed.
- [x] Each field left out, written twice or beside an unknown one is refused at every depth.
- [x] Each bound and each contradiction is allowed at its edge and refused one step past it.
- [x] Two versions stand side by side; the same version with other content is refused from a save, an install, an
      update and two processes at once.
- [x] A stored file with one sign changed is refused, and no other version takes its place.
- [x] A removal names a planted use, and says of none that there is none.
- [x] A bot may list, show and check, and may not save or remove.
- [x] The page of a version that is not installed shows its own rules; one that cannot be read shows null and answers.

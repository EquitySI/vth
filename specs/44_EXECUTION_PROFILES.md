# Spec 44: Execution Profiles

| | |
|---|---|
| **Status** | Ready. Built: the file, its versions, the plugin kind and `vth exec profiles` (FINAL-7610); the trading time, the hard rules, the step of an algorithm and its check (FINAL-7611); the choice for an order and for an account, and the run of `vth exec run` (FINAL-7612); the choice of a strategy and the runs of a live session and of `vth live run` (FINAL-7615, section 15). The comparison of plan and result comes with a later package |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/execution/profiles/` (`document.py`, `read.py`, `model.py`, `words.py`, `store.py`), `vector_trading/services/execution/` (`trading_clock.py`, `rules.py`, `step_check.py`, `algos/pace.py`, `profile_choice.py`, `profile_run.py`, `profile_journal.py`, `profile_report.py`, and in `profiles/` `starting.py`, `start_checks.py`, `order_desk.py`, `own_orders.py`), `vector_trading/extensions/execution_profile_file.py`, `vector_trading/services/plugin_exec_profiles.py`, `vector_trading/cli/commands/exec_profiles.py`, `exec_orders.py` |
| **Decision** | [D-158, D-159, D-161 and D-162](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| **Amends** | [Spec 30](30_MOBILE_REMOTE.md) sections 3.9, 4.1 and 4.2 and [Spec 31](31_BOT_MODE.md) sections 5.2 and 5.3: what a paired device and a bot may ask (section 7.1) |
| **Related** | [35 Execution model](35_EXECUTION_MODEL.md), [37 Plugin packages](37_PLUGIN_PACKAGES.md), [41 Extension interfaces](41_EXTENSION_INTERFACES.md) sections 1.1, 15.6 and 17.3, [43 Logic proof](43_LOGIC_PROOF.md) sections 3.21, 3.22, 3.24 and 5, [docs/cli/13](../docs/cli/13_exec.md), [docs/cli/16](../docs/cli/16_exec_profiles.md), [docs/extending](../docs/extending/execution-profile.md) |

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

The option that names an execution profile is `--execution-profile` (section 12).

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
| `vth exec profiles use <account> [<id>[@<version>]\|none]` | picks the one that an account follows, or none; without a profile it shows the choice (`vt.exec.profiles.choice.v1`, section 12) |

### 7.1 Who may

A person at the PC may use each of them. `save`, `remove` and a pick with `use` run only when they are typed on a
person's own terminal, as a change of a plugin does ([Spec 37](37_PLUGIN_PACKAGES.md) section 5). A bot and a paired
device may use `list`, `show` and `check`, and read the choice of an account. They, and every program, give `check` the text on standard input (`-`): only a
person's own command reads a path. A paired device sends at most 128,000 bytes of text.

| Command | The scopes `mobile` and `operator` | A bot with `platform_access: "read"`, the Father |
|---|---|---|
| `exec profiles list` | no argument, no option | yes |
| `exec profiles show` | one argument, `<id>[@<version>]` | yes |
| `exec profiles check` | one argument, `-`, with the text in `stdin`; it is the third row that takes and needs a `stdin`, beside `bots soul set` and `bots schedules add` | yes |
| `exec profiles use` | one argument, `<connector>:<account>`, which only reads; a second one is refused | yes, and a pick is refused |
| `exec profiles save`, `exec profiles remove` | refused | refused |

`--execution-profile` of `exec run` follows the scope of `exec run`: who may send an order there may name a stored profile,
or none, for it.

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
answers who uses it: the accounts of section 12 and the strategy versions that an assignment gave it, the one in
force and the one that waits for its bar.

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

## 9. Trading time, the slices and what is due

`trading_clock.py`. Pure: the caller hands in every moment. A time is exact to the microsecond and a share of the
order is an exact fraction; nothing is a float.

**Trading time counts only inside the sessions and outside the pauses.** The first moment of a session is in it and
its last one is not; two sessions that touch have no break between them. With `always` trading time is clock time.

| What | How it is worked out |
|---|---|
| the start | the decision when the hours are open, else the next opening of the same trading day |
| the latest end | the start and `after` in trading time, or `before_close` by the clock before the last close that takes place on that day, whichever comes first. It is a moment that is already too late |
| the window | the smaller of `window` and the trading time to the latest end less `last_order_before` |
| the slices | the window divided by the pace, rounded up, at least 1 |
| the slice of now, `k` of `n` | the whole paces of trading time since the start and one more, at most `n` |
| due | the order x `k` / `n`, rounded down to the step; at slice `n` the whole order |
| the last order | from the latest end less `last_order_before` of trading time on; none without it |

* **A run never crosses a night.** It belongs to the trading day of its decision, by the clock of the hours. A
  decision after the last close, on a day that is no trading day, or with no trading time left before the latest end
  has no slice and no order.
* **The hours are what the local clock shows.** On the day of a clock change an hour that the clock shows twice is
  open twice, and one that it skips is not there.
* **The plan of the time stays** when the order becomes another one: `n`, the start and the latest end are those of
  the decision, and only what is due is worked out again.
* **An example.** The file of section 2 and an order of 10, decided at 11:26: `n` is 10. At 11:29:30 slice 4 is due, 4
  of 10. The break starts with 3 filled. At 13:00:00 the trading time is 4 minutes and slice 5 is due: 2 are missing
  and the largest slice is 2, so the order is 2. By the clock 10 would be due, and one order of 7.

## 10. The hard rules

`rules.largest(profile, plan, work, price)` gives the largest order that may go out now, 0 for none, and the name of
the rule that sets it. It is asked for every order, whatever an algorithm answers, and nothing switches a rule off. Of
two rules that give the same the first one of this table is named.

| Name | The rule |
|---|---|
| `timing.latest_end`, `timing.pauses`, `timing.hours` | no order at or after the latest end, in a pause or outside the hours (EXP-R7) |
| `data.max_quote_age` | only on a quote at most that old, and never on one that the connector service would refuse (EXP-R9) |
| `order` | filled + open + unknown + the new order are at most the order (EXP-R4) |
| `size.largest_slice` | all orders of one interval of the pace are at most the share of the order, and at most the value (EXP-R5) |
| `size.volume_share` | what was filled in the last `over` + open + unknown + the new order are at most the share x the volume of that time (EXP-R6) |
| `venue` | the largest order of the venue. What is left below its smallest order is 0 |

Everything is in whole steps and is rounded down. **What is not known gets the strict answer:** an order without a
known result counts with its whole rest, a fill without a time counts everywhere, and nothing more goes out while the
value of an order that counts, the volume or the age of the quote is not known.

**The caller hands over the orders that count.** `orders` are those of this run, `earlier` those of the runs before: a
live session has more than one run in an interval. The earlier ones count for the largest slice and the volume, never
for the order.

**The largest slice.**

* An interval is one pace of trading time from the start. The intervals go on after slice `n`, so the last order has
  room of its own; the number of the slice stays `n`.
* An order counts with what it filled inside the interval and with its whole rest while it is open or unknown,
  whenever it was sent. One that was taken back counts with what it filled there.
* For an earlier run, whose intervals began elsewhere, the time is the last whole pace: a new run opens no new room.
* The value is that of the caps of an account: `trusted_price`, the limit of a BUY and the larger of limit and bid of
  a SELL. The quantity below it comes from the function that cuts the orders of a live session (`live_cut.cut_qty`).

**The share of the volume.**

* `over` is trading time and goes back into the trading days before, so the first minutes of a day count with the last
  ones of the day before.
* **The file knows no holidays.** A holiday on a weekday of `days` counts as a trading day whose minutes have no bar,
  and each of these counts 0. After one the volume is smaller, never larger.
* A bar counts when it is closed and lies whole inside the time; one that began before it does not. A fill counts from
  the first moment of the time on.
* A minute without a bar counts 0, so the caller says from when on its bars are complete (`bars_since`). When they do
  not go back over the whole time, nothing goes out.

**Own orders are taken back before the hours end, a pause or the latest end** (`Schedule.take_back_at`): one second
before, and from that second on no order rests, also the rest of one that crossed. That second is enough for a caller
that looks at least once a second. **A caller that looks less often must take its orders back earlier,** at the last
look before that second. A run looks at that second itself (section 13).

## 11. One step of an algorithm

An algorithm of contract revision 2 ([Spec 35](35_EXECUTION_MODEL.md) section 4) has one more pure method,
`next_step(view)`. It gives exactly one of four answers:

| Answer | Meaning |
|---|---|
| `Place(qty, price, cross)` | send one `LIMIT` order; with `cross` it does not rest |
| `TakeBack(client_order_id)` | take one own open order back; its final state is read before anything new goes out |
| `Wait(until)` | look again at that time at the latest |
| `Finish(reason)` | nothing more to send |

**The view** (`StepView`) has the time and the trading time since the start, the order, the constraints, the quote
when an order may go out on it, what is filled, open and unknown, the own open orders with their age, the slice of
now, how many are over and what an even pace has due, the largest quantity that may go out and the rule that sets it,
the smallest order of the venue, the price rules of the profile, whether the last order is due and whether an order
may rest, the next time with something new, the latest time to wait for, and the options. It has no connector, account
or clock.

**The check** (`step_check.ask`) builds the answer again from plain values and asks the hard rules for its price and
quantity. It is refused with a name when it is none of the four; for a quantity that is no whole number of steps,
below the smallest order or above what may go out; for a price off the tick or worse than the limit of the order; for
an order to take back that is not open; for a time to wait for that is not after now, or after the next moment at
which own orders are taken back; and for an end while an order is open or unknown or enough for an order is left. An
algorithm that raises has given no step either. A refused step is an answer (`RefusedStep`), never an exception.

Two answers are never the algorithm's: an own order that may not rest any longer is taken back, and at the latest end
the run is over.

**The even pace** (`algos/pace.py`, `follow(view)`) is the whole answer for an algorithm with even slices. One with a
curve hands over the weight of each slice; no algorithm of the core does yet.

* It follows the real position: missing is what is due less what is filled, open or unknown, never below 0. An order
  goes out when the missing reaches the smallest order of the venue, for the missing and at most what may go out.
* While an own order is open, or its result is not known, no new one goes out. The hard rules alone would allow
  another. How long a run waits for a result is a rule of the run, not of the pace.
* A passive order goes to the best price of the own side and is taken back after `rest_for`. A crossing one goes to
  the best price of the other side.
* It crosses with `first: cross`, for the last order, and when at least `cross_when_behind` slices are over and not
  filled. When the limit of the order forbids that price, a profile that rests goes on resting at a price within the
  limit, and one that only crosses waits.
* After a break or a time without data the order is the largest slice at most, not all that was missed.

## 12. Which one an order follows

**The narrowest choice counts** (EXP-R2): that of the order, else that of the strategy, else that of the account, else none.
It counts whole, and two are never mixed. `none` is a choice too. The choice of a strategy is for the orders of that
strategy, so never for `vth exec run`.

* **For one order:** `vth exec run --execution-profile <id>[@<version>]|none`. Without a version it is the one of section 6.
* **For an account:** `vth exec profiles use <connector>:<account> <id>[@<version>]|none`. It is one row of the table
  `execution_profile_choices` of the store (migration `0009`): the id, the version, the SHA-256 of the file and the time. It
  is not in the encrypted document of the account. A store without the table says that none was picked.
* **The version and the hash are fixed at the choice.** An update of a plugin changes nothing. When the version was removed
  and stored again with other content, the choice is `EXEC_PROFILE_INVALID` until a person picks again; with the same
  content it is taken.
* A profile that cannot be used, or whose algorithm is not here or follows none, is refused at the choice, and the earlier
  one stays. A pick needs the account; to take a choice away does not, and a choice outlives its account.
* **Reading a choice changes nothing:** it opens the store read only, makes no file and waits for no writer. It shows what
  was picked and when, the problem with its code, and a higher version that is here.

**A chosen one is never passed over.** Each of these refuses a new order before anything is written or sent; for a run that had
begun see section 13. No other
profile takes its place, and no default stands in for a missing value.

| Code | When |
|---|---|
| `EXEC_PROFILE_MISSING` | the profile or the version is not on this computer; the text names the plugin and the command |
| `EXEC_PROFILE_INVALID` | the file is incomplete, contradicts itself or was changed, or its hash is not the one of the choice |
| `EXEC_PROFILE_ALGO` | the algorithm is not installed, has another major version, follows none (contract revision 1, `market`, `limit`), or refuses its options |
| `EXEC_RULE_TIME` | the hours are over for this trading day, or no trading time is left before the latest end |
| `EXEC_RULE_SLICE` | the largest slice is below the smallest order of the venue |
| `EXEC_RULE_VOLUME` | the profile has a volume share and no 1-minute bars of the symbol are kept here; the text gives the `vth data follow` command |
| `EXEC_RULE_DATA` | the venue gives no quote for the symbol, or none that is new enough. Before the opening only a venue that gives none at all |

All of them have exit code 1. While a profile is in force, `--algo`, `--window`, `--interval`, `--param`, `--touch`,
`--lookback-days`, `--fallback` and `--max-quote-age-seconds` are `EXEC_PARAM`. A venue that takes no resting `LIMIT` order is
`EXEC_PARAM` too.

**What follows none.** `vth connectors submit`, the order ticket and the export act are single orders with the price that was
typed. Their dry run says so, in the passing check `execution_profile`, when the account has one. A live session and
`vth live run` work the order of each bar by the one in force (section 15).

## 13. The run

`vth exec run` works the order until its end. Without a profile it is the run of [Spec 35](35_EXECUTION_MODEL.md), with
the same plan, ids, requests and journal rows; its report has only the new key, null (EXP-R3).

**One look** (`ProfileRun.look`) is one call. It reads the own orders and the fills, asks for the next step, does it and says
when the next look is due. From the second of `take_back_at` on it takes back what it knows to be open before it reads, and
also what its last step sent before it says when to look again (EXP-R7). It never sleeps and takes the time from its caller,
so several runs can be worked side by side. The next look is a tenth of the pace later, at least every 15 s and at most every
2 s. It is also due at each second that the rules name, whatever that distance is: one second before a break, a pause or the
latest end, the opening, and the time of the last order. While a result is missing, and from the last order on, it is due
after 2 s.

**An order.** The algorithm proposes a step, which `check_step` and the hard rules of section 10 judge again for every
single order. It goes out as a `LIMIT` order through `ConnectorService.submit`, with two limits of the profile in
`CallerLimits`: what the largest slice leaves in value, and the age of the quote. The service takes the smaller cap and the shorter age
(EXP-R12), and keeps the demo check, the caps, Halt and the one-time send. Right before the send journal line the time, a
halt and a stop are read once more.

**What may have reached the venue counts as sent until its result is read** (EXP-R10). Whether it may have says what the
service wrote down before it sent, never the error. While a result is missing nothing new goes out. A result is:

* the whole order is filled;
* its send was answered as filled: all of it is filled, whatever the list of fills shows by then. Until that list shows a
  fill, it counts with the time at which the run learnt of the answer. The same holds after a crash: the order audit has
  the answer, and the row `profile_sent` has it too;
* the connector looks the order up and finds a final state. One that cannot go by the client id is asked about an order
  without an answer only after 90 s, because it could show an equal order of somebody else;
* where the connector cannot look one up: the cancel was confirmed and the open orders no longer list it. That an order
  without an answer is not listed says nothing. Only for an order of an earlier attempt that the venue had acknowledged
  it is the result, once nothing was sent about it for 90 s.

**A fill counts by its time** in the interval of the pace and in the volume share; a quantity without a time counts in all
of them. So what is filled of an order that is over, and in no fill of the list, counts with the time of the answer or the
read that settled the order. What a row `profile_settled` of an earlier attempt says an order filled counts with the time of
that row, which is written after the read that saw it. So a run goes on in the next interval, also after a crash and while
only a look-up says what an order filled (EXP-R22).

**What is taken of the venue's list of fills.** A fill is in that list before its order leaves the list of open orders. This
is assumed, and nothing here can check it of a venue. It matters where an order cannot be looked up and no answer said
filled: an order whose cancel was confirmed, one that was answered as canceled or expired, and one of an earlier attempt that
is no longer listed. When the assumption does not hold, such an order can be counted with less than it filled, and the run can
send the missing part again: for each such order at most what it filled and the run had not read when it counted it, so at
most its quantity, and these amounts add up over the orders of a run. Neither the answer to a send nor a cancel says how much
was filled.

| What happens | What the run does |
|---|---|
| a hard rule allows nothing now | it waits; one journal row with the code when the reason changes |
| a cap of the account refuses | it waits for the next slice; one row |
| the venue rejects an order | it takes its open orders back and is `STOPPED` with the code of the venue |
| a send or a cancel has no answer | it only reads until the answer is known, at most 90 s; then it is `STOPPED` and shows the quantity as unknown. An order that is known to be open is still taken back when its time is over |
| Halt | it writes nothing any more, cancels included, and is `STOPPED` (EXP-R15) |
| a person stops it, also by an interrupt or a terminate signal | it takes its open orders back with at most one cancel for each, waits for their results and is `STOPPED` (EXP-R15). When all is filled by then it is `DONE` |
| the algorithm gives no legal step | as for a rejected order, with `EXEC_PLUGIN` |
| the process dies | the same command with the same `--parent-id` first settles what is open, then goes on while trading time is left |

**The end** is done here and not by the algorithm. In all three cases nothing of the run is left open at the venue.

* `last-order`: at the latest end less `last_order_before` the open order is taken back and its result is read. Only then the last
  order gets its size: the rest, inside every hard rule. It crosses. When a cap refuses it, it is tried again in the
  next interval while there is time.
* `cancel`: the open order is taken back, and a rest is `EXPIRED` with `EXEC_UNFILLED`.
* `leave`: the same, and the rest is accepted: `DONE` with `rest_qty`, exit code 0.

**A run keeps what it started with** (EXP-R16). The first row of the journal, `profile_plan`, is on the disk before the first
order. It holds the order; the id, version, hash, values and text of the profile; the version of the algorithm; the time of
the decision, the touch and its middle; where the choice came from; and `price_unit`, the `quote` of the instrument as the
connector gives it. A rerun goes by that row, also when something newer was installed.

* The same `--parent-id` with another profile, another order, or of a run without one is `EXEC_PARENT_CONFLICT`. So is a row
  that cannot be read, and a second process on the same run.
* Without `--parent-id` the command goes on with the newest run of the same order and profile that has not ended. The id of a
  new one is derived from the order, the profile and the second of the decision.
* Without `--parent-id` one command at a time works an order by a profile (EXP-R18). Before it looks for a run it takes a lock
  named from the order and the id of the profile, not its version, and holds it to its end; the operating system frees the
  lock of a process that died. While it is held, the same command is `EXEC_PARENT_CONFLICT` and sends nothing. Such a command
  never goes on with a run that has ended (EXP-R19): under the lock of the run it reads the rows again, and an ended run is
  `EXEC_PARENT_CONFLICT`.
* A command with a `--parent-id` takes no lock of the order. Before it looks for its run it takes a lock of its start, named
  from the order, the profile and its id, and lets go of it when the run has its first row. A command without an id sends
  nothing while a start lock of its order is held, because it could not find that run yet (EXP-R21). Commands with ids do
  not turn each other away, and no lock holds back another order (EXP-R20).
* When the profile is missing or was changed, or the algorithm is missing or has another version, a rerun takes its open
  orders back, reads their results, sends nothing new and is `STOPPED` with `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_INVALID` or
  `EXEC_PROFILE_ALGO`. The first row has all that this needs.
* A run of an earlier trading day is over. A rerun settles it, sends nothing new and ends it; a new order takes one more
  command.

The other rows are `profile_started`, `profile_order` (on the disk before the order is handed over), `profile_sent`,
`profile_not_sent`, `profile_take_back`, `profile_taken_back`, `profile_filled`, `profile_settled`, `profile_waits` and the last one,
`profile_done`, `profile_expired` or `profile_stopped`, with the filled, the left and the unknown quantity. They are in the
journal of the account ([Spec 35](35_EXECUTION_MODEL.md) section 11). `--ndjson` prints the changes among them as events.

**The report** is `vt.exec.run.v1` with the key `execution_profile`: the id, the version, the hash, `from` and the rules with
their kind, the decision, the unit of a price, the latest end, `rest_qty` and `unknown_qty`. Each slice is one order as it
went out.

**A dry run** shows the slices of an even pace, the latest end, the rules, and in `errors` all that would refuse the order now. It
waits for nothing, sends nothing and writes no row of a run. `orders_per_day` and `value_per_day` compare the plan with the daily caps
for each UTC day, with what the guard has counted today (`CAP-R1`), at the price of the decision and in the currency of the
caps. A day that does not fit is one sentence in the text and refuses nothing. An order that is sent again, and the last
order, count too, so a run can need more than `planned`.

## 14. Acceptance checklist

- [x] The file of section 2 without `at_end` is refused with `timing.at_end` and what is allowed.
- [x] Each field left out, written twice or beside an unknown one is refused at every depth.
- [x] Each bound and each contradiction is allowed at its edge and refused one step past it.
- [x] Two versions stand side by side; the same version with other content is refused from a save, an install, an
      update and two processes at once.
- [x] A stored file with one sign changed is refused, and no other version takes its place.
- [x] A removal names a planted use, and says of none that there is none.
- [x] A bot may list, show and check, and may not save or remove.
- [x] The page of a version that is not installed shows its own rules; one that cannot be read shows null and answers.
- [x] The example of section 9: at 13:00:00 the order is 2, not 7.
- [x] Before the open, in the break, after the last close and on both sides of each edge a decision has the start, the slices and the
      end of section 9, also on the days of a clock change.
- [x] Each hard rule holds for every drawn order, fill, bar and quote (EXP-R4 to EXP-R9).
- [x] An algorithm that raises, answers something else or asks for more is a refused step with a name.
- [x] The five test packages of revision 2 get the verdict that each was made for.
- [x] An order follows the narrowest choice; a chosen profile that is missing, changed or without its algorithm refuses it with 0
      requests that write.
- [x] A version that was removed and stored again with other content is refused for the choice of an account, and a rerun only
      takes its orders back and stops; with the same content it is taken.
- [x] The saved runs of before give the same bytes without a profile; the report has only the new key, null.
- [x] Each row of the table of section 13 and each of the three ends, on the fake venue, with nothing left open at an end.
- [x] A process that dies after each row and each call goes on with what it started with and never sends more than the order.
- [x] A dry run of 10 slices with 4 orders sent today does not fit a cap of 12 and fits one of 14.
- [x] A bot and a paired device read the choice of an account and cannot pick.
- [x] A live session and `vth live run` work the orders of a bar by the profile in force, and say which one.
- [x] The example of section 15: ten bars of one minute are one run that ends at 10:14.
- [x] The choice of a session is the one it started with: a change ends it, and a session without a profile sends what it did.

## 15. A live session and `vth live run`

> Built (FINAL-7615, #1408): `services/live_profile.py`, `live_profile_runs.py` and `live_profile_session.py`. The
> session is [Spec 33](33_LIVE_CONNECTORS.md) section 14.14, the choice of a strategy [Spec 40](40_STRATEGIES.md)
> section 10.7, the rules `EXP-R13` and `EXP-R17` [Spec 43](43_LOGIC_PROOF.md) section 3.25.

**Which one counts** is section 12: the choice of the strategy version that the account runs, else that of the
account. It counts for the bars of the account, and for a session it is the one in force at its start.

**One order, one run.** Each order that a bar decides is one run, with the cap of the run (`--max-order-value`) and the
limits of the profile. The close of the bar is the price of the decision. The price rule of a venue without MARKET
orders is not used. For `--max-orders-per-bar` a run counts once; each of its orders counts in the account's
`max_orders_per_day`. A run is named by the `client_order_id` that the order of the bar has, and each of its orders by
the id of the bar it goes out in, with `-0000`, `-0001` and so on, so a session finds its orders and fills as before and
no bar is worked twice.

**A run follows the newest decision** (`EXP-R13`). It works until its end or until the next bar:

| At the next bar | What happens |
|---|---|
| before it is decided | every run takes back its open order and reads the result; a passive order so rests for at most one bar |
| the same side is still wanted | the run goes on. Its start, its slices and its latest end stay; its order is now what it has filled and what is still wanted |
| the other side is wanted | the run ends, and a new one starts for the other side |
| no order for the symbol: nothing is wanted, it was refused, or a limit left it out | the run ends |
| no new bar comes, or the session waits | nothing goes out once the newest decided bar is more than two bars old; the clock of the run goes on |

Example, bars of 1 minute, window 10m, pace 1m, `after` 14m, BUY 10 decided at 10:00. At 10:03 the run has 3 and the
bar wants 7 more: slice 4 is due, 1 goes out, the end stays 10:14. At 10:04 the bar wants 4 less: the run ends with 4,
and a sale of 4 starts.

**Smaller first.** A run that makes a position smaller, by its absolute size, starts at once. One that opens or
enlarges a position starts when those of the first kind that were there when it was first wanted have ended. Its start,
slices and latest end count from then, and each new bar gives it its quantity again or drops it.

**A new run opens no new room.** The volume share counts every fill of the session on the symbol, and the largest
slice every order it sent there on the same side in the last pace of trading time, also of runs that are over. A
changed side, a restart or a run after a run changes nothing in these two limits.

**The hours must fit the bars.** A profile is refused with `EXEC_PROFILE_BAR` when no bar of the strategy closes while
trading time of the profile is left, at the choice for a strategy and at the start of a session or of `live run`
([Spec 40](40_STRATEGIES.md) section 10.7). A decision after the close is not kept for the next day: no order leaves
for a bar that is more than two bars old.

**What a rule refuses** is a `rejected` row with the code, not a failed bar. A rest is reported, and the next bar
decides from the real position. An error of the venue counts as it does for a bar. Each single step of a run may take at
most 300 s.

**After a crash** the session takes back what is open and decides its first bar anew. The runs of before are over; their
orders still count.

**A choice that changes** ends the session as a changed version does: each run takes back its open order with one
cancel, and nothing more is sent (Spec 33 section 14.14, where the exceptions are).

**On paper** a bar shows the schedule of each order and sends nothing. `vth paper start` has no execution profile: its
simulator fills at the bar.

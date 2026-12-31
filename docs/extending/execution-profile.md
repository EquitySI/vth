# An execution profile as a plugin

An execution profile is one file that says how an order is worked: the algorithm, the timing, the price, the sizes
and the age of the data. It holds no code, no host and no credential, so installing one runs nothing. This page writes
one, tries it here and publishes it. `<you>` is your GitHub login in lower case.

The fields and their limits are [Spec 44](../../specs/44_EXECUTION_PROFILES.md) sections 2 to 4, the commands are
[`vth exec profiles`](../cli/16_exec_profiles.md), and ids, releases and updates are in
[Publish, release and update](releases.md). It is not a market profile: that one describes the fees, lots and hours
of a market.

## 1. Write the file

`execution-profile.yaml`, whole. This one works a futures order in even slices:

```yaml
schema: vt.exec.profile.v1
id: calm-open
version: 0.1.0
title: Calm open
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

* **Write every field.** Where a rule does not apply, write `none`. vth fills nothing in, and refuses a file with a
  missing field, so your file means the same in every version of vth.
* **Put text in quotes when YAML reads it as something else:** the major version of the algorithm (`"2"`) and each
  session (`"09:00-11:30"`).
* **The hours are yours to state**, with their time zone. For a market that never closes write `hours: always`, give
  `after` a time and write `before_close: none`. The file knows no holidays: without a fresh quote nothing is sent.
* **You cannot say which rule is hard.** vth does: a run never breaks `latest_end`, `at_end`, the sizes and the age of a
  quote, and follows `window`, `pace` and the price rules as aims.
* **The numbers must fit together.** Ten slices of at most 0.05 of the order cannot reach the order, and the file is
  refused. The message names the field and what is allowed.

## 2. Try it here

```text
vth exec profiles check execution-profile.yaml
vth exec profiles save execution-profile.yaml
vth exec profiles show local/calm-open
```

`check` shows every rule in one sentence. Read them: that is what a person sees who installs your plugin. A saved
version never changes; for another try raise `version`, or remove it with
`vth exec profiles remove local/calm-open@0.1.0`.

## 3. The folder

```text
execution-profile/<you>/calm-open/
  README.md                       the listing and the description
  LICENSE
  src/execution-profile.yaml      the file, and nothing else in src/
  assets/                         pictures of the README, optional
```

`id` in the file is the name of the folder. The template of the community repository has no execution profile yet, so
start from the files of this page. `README.md` starts with the listing:

```markdown
---
kind: execution-profile
title: Calm open
summary: Even slices over ten minutes of trading, passive first.
tags: [vth-community, futures, twap]
license: MIT
support_url: https://github.com/<you>/<repository>/issues
changelog:
  "0.1.0": First release.
---
Say for which market and which size of order it is meant, and when not to use it.
```

## 4. Check it

```text
python -m vector_trading.extensions.check --type execution-profile --entry execution-profile/<you>/calm-open
```

It runs offline. `MAN-PARSE` names the field of a file that vth would refuse, `ENT-FILE` a file that does not belong
there, and `ENT-RELEASED` a version that was released with other content: for an execution profile that is any other byte,
also in a comment.

## 5. Install and release it

```text
vth plugins install <you>/calm-open --path execution-profile/<you>/calm-open --dry-run
vth plugins install <you>/calm-open --path execution-profile/<you>/calm-open
vth exec profiles show <you>/calm-open@0.1.0
```

The dry run prints the file and where it is stored. No restart is needed. A release is a commit with a tag, and its line
stands in a catalog of version 4 ([Release a version](releases.md#3-release-a-version)).

**An update never changes how somebody's orders are worked.** It stores your new version beside the old one, and a person
chooses it. `vth plugins remove <you>/calm-open` removes every version and names the accounts and strategies that use
one before it asks.

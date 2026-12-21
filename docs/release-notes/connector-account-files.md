# Release Notes: Connector Account File Names

Applies to `vector-trading` 0.1.0.

## After installing: stop and start every `vth` process

Stop and start every `vth` process once the release is installed: the server (`vth serve`), the
bots, the schedules, every open terminal running `vth`, and every running execution
(`vth exec run`). A process started before the install names the connector account
files by the rule it started with, and a process started after it by the new rule, so the two
would read and write different files of one account.

## What changed

Every file of one connector account under `<home>/connectors` is named `<stem><suffix>` from the
account's stem (Spec 33 section 5.6): the credential document, the halt file, the send journal,
the order audit, the account trail, the fill journal, the execution journal (`.exec.jsonl`), the
`connectors doctor` record (`.health.json`) and the order book of the bundled fake venue
(`.fake.json`). An account whose connector and account ids hold only `a-z`, `0-9` and `_` keeps
the name `<connector>-<account>`; `fake-otp:main` and `fake:otp-main` have files of their own.

The first `vth` command that opens the connector accounts gives each account's files their names.
It renames nothing and refuses with `CONNECTOR_CONFIG` when two accounts could own one file, or when
a new name is already taken; the error names the file. Move that file out of `<home>/connectors`,
or rename it to the file name of the account it belongs to, and run the command again.

While that refusal stands, `vth connectors halt <connector>:<account>` still halts the account: it
writes the halt file, exits 0 and warns that the file move is pending. Every other
`vth connectors` command reports the refusal until it is settled.

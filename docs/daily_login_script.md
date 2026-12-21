# A daily login script

Some brokers hand out a trading token that lasts a day. A small script of your own can log in each
morning and keep the fresh token where a bot's commands can read it. This page sets that up with a
**command schedule**: a schedule that runs a program you registered, with no agent and no chat
turn ([Spec 32](../specs/32_BOT_ORGANIZATION_AND_SCHEDULES.md) sections 7.8, 7.9, 8.11, 10.16).

The example uses a bot `ops` and a script `~/scripts/broker_login.py`. Any language works; the
script only has to follow two rules:

- it reads its inputs from environment variables (here `BROKER_API_KEY`);
- it writes what it wants to keep as `NAME=value` lines to the file named by `VT_SECRET_OUT`.

```python
#!/usr/bin/env python3
"""Log in and hand the token to vth (an example; call your broker's API instead)."""
import os

key = os.environ["BROKER_API_KEY"]
token = log_in(key)  # your broker's login call
with open(os.environ["VT_SECRET_OUT"], "w", encoding="utf-8") as out:
    out.write(f"BROKER_TOKEN={token}\n")
print("logged in")  # goes to the run log; never print the token
```

## 1. Register the script (your own terminal)

Registering a command and storing a secret work only on a command you type on your own terminal.
The web and desktop apps, the phone, the server and every bot are refused, and the refusal shows
the command to type.

```sh
vth bots secrets set ops BROKER_API_KEY          # asks for the value; it is never an argument
vth bots commands add ops broker-login \
    --program /usr/bin/python3 --arg=$HOME/scripts/broker_login.py \
    --file $HOME/scripts/broker_login.py \
    --secret-env BROKER_API_KEY --secret-out BROKER_TOKEN --timeout-seconds 120
vth bots commands list ops                       # Pins: ok
```

vth pins the program and every `--file` by their SHA-256. If the script changes, the next run stops
with `COMMAND_CHANGED` and runs nothing: check the change, then register it again with
`--replace`.

## 2. Schedule it

From the terminal:

```sh
vth bots schedules add ops daily-login --name "Daily login" --command broker-login \
    --repeat daily --time 08:30 --tz Asia/Ho_Chi_Minh --dry-run   # the next five runs
vth bots schedules add ops daily-login --name "Daily login" --command broker-login \
    --repeat daily --time 08:30 --tz Asia/Ho_Chi_Minh
```

Or ask the bot in a chat on the PC: "log in to my broker every day at 8:30". Its `schedule-task`
skill lists the commands registered for it, shows you the next five runs with `--dry-run`, asks
you, and adds the schedule after your yes. From the phone, or inside a scheduled turn, the bot
cannot add it: vth answers `BOT_CONFIRM_REQUIRED` with the command for you to run at the PC.

## 3. Check it

```sh
vth bots schedules run ops daily-login          # run once now: Run daily-login.<time>: ok
vth bots schedules runs ops daily-login         # history, newest first
vth bots schedules log ops <run_id>             # the output, exit code and status of one run
vth bots secrets list ops                       # BROKER_API_KEY, BROKER_TOKEN (names only)
```

The token is kept only in `bots/ops/.secrets/BROKER_TOKEN.enc`, encrypted with the key in
`bots/.schedules/secrets.key`. It is never written to the run line, the run log, the audit log or
a chat. A value the script prints by mistake is replaced by `[secret]` in the run log.

Schedules fire only while `vth serve` or `vth bots schedules daemon` runs.

## Limits

- A login that needs a one-time code from you each time cannot run unattended; such a run ends
  `failed` and its log says why.
- Command schedules run on the main PC. A home that holds bot secrets is not offered as a worker
  node (`vth nodes ready`).

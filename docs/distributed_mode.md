# Distributed mode: workers, laptops and the desktop app

One machine is the **main**. It keeps the runs, the accounts and their keys, live trading,
schedules, paper sessions and the datasets. Other machines can help in two ways:

* a **compute worker** runs backtests, optimizations and data downloads that the main sends it, and
  hands the results back;
* a **remote** (a laptop's browser, the desktop app or the phone app) controls the main.

Everything goes through the main: the main dials its workers, and remotes pair with the main only.
Live trading, accounts, keys, schedules and paper sessions never leave it, and nothing fails over
when it is away. The contract is [Spec 42](../specs/42_DISTRIBUTED_MODE.md) and
[Spec 28](../specs/28_CLI_CORE_AND_CLIENTS.md) sections 3.1 to 3.4; the decisions are
[D-140](../specs/24_DECISIONS_AND_OPEN_QUESTIONS.md).

## Before you start

* Put the main and the workers on one private network: a LAN or a VPN. Remote mode refuses a
  public address unless you pass `--allow-public`.
* Use `--tls` for a worker on another machine. The main talks plain `http` only to a worker on its
  own loopback address.
* Give each worker **its own home** (`--home` or `VT_HOME`). A worker refuses to start from a home
  that holds a connectors key, an account file or `VT_CONNECTORS_KEY`: a worker keeps no
  credential. Two homes can share one machine; give them different ports.
* Install the same vth on both sides. The node protocol is 1; a side outside the other's range is
  refused with a message that names the side to update.
* Install, at the worker's own console, the plugins your alphas import, at the versions the main
  has. The main refuses a worker whose plugin is missing or at another version, and says which.
  Datasets need no step: the main sends a worker the datasets a job reads when it lacks them.

## Add a worker

**1. At the worker**, start the node server and make a code:

```
vth serve --node --tls
vth nodes pair-code
```

`vth serve --node` is remote mode for a worker: it binds a VPN or LAN address (`--host auto`, the
default), port 8765, starts no scheduler and prints a line that starts with `worker`. Its name is
`--name`, or the machine's host name. In a second terminal, `vth nodes pair-code` prints the node id,
the address, the certificate fingerprint, a code (single use, 300 s by default, `--ttl` 60 to 900)
and the exact line to type at the main, for example:

```
vth nodes add https://192.168.1.20:8765 --code ABCD-EFGH --fp 3f9a...e41c
```

**2. At the main**, type that line. The main checks that the certificate has that fingerprint,
pairs, checks that the worker proves its node id, and keeps the token; it never prints it. Then:

```
vth nodes list                        # the workers this main added, with their last known state
vth nodes status                      # ask each worker now
vth nodes ready n_0123456789abcdef    # what that worker holds: datasets, plugins, its spool
```

The `nodes` commands take the worker's node id (`n_` and 16 hex, in `vth nodes list`); `--on` takes
the node id or the worker's name.

`vth nodes status` gives each worker a state: `connected`, `incompatible` (another version, or
another home answers at the address), `revoked`, or `unverifiable` (it did not answer). A worker
that does not answer is unverifiable, never "stopped".

In the web UI the same steps are under Workers, Add worker, with the address, the code and the
fingerprint.

**A copied home.** The node id comes from `<home>/remote/node_key.pem`. A home copied from another
has the same id, and the main refuses it: on the copy, remove that file and make a new code.

## Run a bot's command on a worker

A schedule of kind `command` can run its program on a worker instead of the main. It is off until
the worker's owner turns it on **at the worker**:

```
vth serve --node --tls --accept-commands
```

From then on a main paired with this worker can run any program on the worker's `PATH`, as the user
that runs `vth serve`. There is no sandbox. Use it only for a main you trust, and run the worker as a
user that may do no more than its jobs need.

At the main, register the command and name the worker:

```
vth bots commands add ops hello --program /usr/bin/python3 --arg=/path/hello.py --file /path/hello.py
vth bots schedules add ops hello5 --command hello --every 5m --on worker-box
vth bots schedules run ops hello5 --json      # node_id is the worker's
```

* The worker finds the program by its name on its own `PATH`; the pinned files travel with the run.
* A command that uses a secret, stores one or has a working directory stays on the main. Do not write
  a password or a key into a pinned script: vth cannot see it there and would send it.
* When the worker is away, busy or does not accept commands, the run is `skipped` with reason
  `placement`. No other machine takes it.
* When the worker goes silent during a run, the run ends `failed` with `LOST`, and nothing runs it
  again: check at the worker what the program did.

## Run a job on a worker

Here `box` is the worker's name and `my_momentum` an alpha file of the main's alphas folder:

```
vth data download --id example_sim -s synthetic -m factor-sim --symbols ALPHA,BRAVO,CHARLIE \
    --interval 1d --start 2021-01-01 --end 2024-12-31 --on box
vth backtest -a my_momentum -d example_sim --on box
vth optimize -a my_momentum -d example_sim -g 'lookback=[10,20,40,60]' --on auto
```

* `--on NAME` (a node id or name) uses that worker or refuses the call with the reason; it never
  moves the job somewhere else.
* `--on auto` takes the only ready worker, the main when none is ready, and asks you to name one
  when several are.
* `--on main`, or no `--on`, runs on the main. Nothing goes to a worker unless you ask.
* A backtest or an optimization on a worker needs `--dataset` and `--alpha` or `--combine`. A
  download goes to a worker only from a source with no login; a broker market's dataset downloads
  on the main.

To see first which worker can take a job, and what each one lacks:

```
vth jobs places optimize --alpha my_momentum --dataset example_sim
```

It asks every worker now and starts nothing. A dataset a worker lacks is sent when the job starts,
unless it is over 4 GiB; a missing plugin you install at the worker. A worker that does not answer
is `not checked`, which does not mean that something is missing there.

The answer ends with `ran on box (n_...) (named by you: box), job jb_...`, and the run is in the main's
store as if it ran there. `vth jobs list` and `vth jobs show ID` show every job, where it ran and
why; in the web UI they are under Jobs. The Setup, Optimize and Download forms have Run on, which says
what each worker lacks before you start.

## Pair a laptop or the desktop app

At the main, start remote mode and make an `operator` code:

```
vth serve --remote --tls
vth remote pair --scope operator
```

* **A laptop:** open the link it prints (the server's root address) in a browser, type the code
  and a name for the laptop. The browser keeps the device token in a cookie its pages cannot read.
* **The desktop app:** open Devices, This app as a remote, and enter the main's address, its
  certificate fingerprint (`vth remote status` shows it) and the code. Every command of the app
  then runs on that main.

A laptop or the desktop app can start backtests, alpha setups, optimizations and downloads and
choose where they run (Run on), control paper sessions and schedules, halt an account and list or
cancel jobs. It can never run live, touch a key or an account's setup, pair or revoke a device, or
retry or import a job. A code lasts at most 900 s and works once; a device not used for 90 days is
revoked. Revoke one at the main with `vth remote revoke ID`.

`vth serve --host <address> --allow-remote` still exists, but it serves every command with no
login; use remote mode for a laptop.

## Recover a lost worker

First ask, then act:

```
vth nodes status n_0123456789abcdef
vth jobs list --state running
vth jobs show jb_0123456789ab
```

A job on a worker that does not answer stays `running` with health `unverifiable`: it may still
run there. After 90 s without an answer the main sends a stop; only when that also fails is the job
`lost`. Choose the case below.

### The worker is off or the network is down

Bring the worker back with the same home and the same address, and start `vth serve --node --tls`
again. Then:

* A job that ended while the main could not reach the worker waits in the worker's spool for 7
  days. `vth jobs import ID` takes it now; a `vth serve` of the main (started without
  `--no-scheduler`) does the same for every waiting job, at start and every 15 s.
* A job that was running when the worker stopped is `lost` there on its next start. Run it again:

  ```
  vth jobs retry jb_0123456789ab --on auto
  ```

  `jobs retry` takes a `failed`, `cancelled` or `lost` job of `backtest`, `optimize` or
  `data download` and runs it again as a new job, through the same placement rules (`--on NAME`,
  `auto` or `main`). Compute jobs are deterministic and change no account, so a retry is safe.

### A stop was not confirmed

`vth jobs cancel ID` asks the worker at once and answers `stop: sent` or `stop: stop_unknown`. The
job stays `running` until the worker says it ended. Run `vth jobs cancel ID` again to send the
stop again. To stop waiting, `vth jobs cancel ID --mark-lost` makes it `lost`: a result the worker
sends later is not imported. Then retry it elsewhere if you need it.

### The worker's address or certificate changed

The main pins the worker's address and certificate fingerprint. A worker that moved to another
address, whose certificate was made again (it is made again when it expires after 365 days or no
longer covers the address the worker serves on), or whose home was rebuilt does not match them, and
`vth nodes status` shows it `unverifiable` with the reason. Pair it again:

1. At the main, `vth nodes revoke n_0123456789abcdef`. It unpairs at the worker when the worker answers
   (`worker_confirmed`), forgets the token and cancels the jobs placed there that had not started.
   Jobs that were running there settle `lost` (`WORKER_REVOKED`) at their next check, such as
   `vth jobs import ID`.
2. At the worker, when the revoke was not confirmed, end the old pairing there too:
   `vth remote devices` lists it (platform `worker`), and `vth remote revoke DEVICE_ID` ends it.
3. Add the worker again as in [Add a worker](#add-a-worker): `vth nodes pair-code` at the worker,
   the printed `vth nodes add ...` line at the main. The same node id can be added again once it
   was revoked.
4. Retry the jobs that were lost: `vth jobs retry ID --on box`.

Results the old pairing left in the worker's spool are for the old pairing only; the new pairing
cannot import them, and the worker removes them after 7 days.

### The worker says "incompatible"

Read the reason. A `VERSION_MISMATCH` names the side to update: update it and run
`vth nodes status` again. "another node answers at this address" means another home is serving
there: check the address, or revoke and add the right worker.

### The main was away

Workers finish what runs and keep the results in their spool: at most 32 results or 4 GiB, and a
new job is refused (`SPOOL_FULL`) while it is full. `vth nodes ready ID` at the main shows the
worker's spool. When the main is back, its `vth serve` takes the waiting results within 15 s, or
`vth jobs import ID` takes one now. Live trading, accounts and the per-account halt never moved, so nothing there needs
recovery.

## Remove a worker

`vth nodes revoke ID` at the main. The worker, when it answers, stops that main's running jobs and
drops the results it kept for it. Stop `vth serve --node` at the worker when it is no longer
needed.

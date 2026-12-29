# Your first data source

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

A data source is a Python class that reads bars from a vendor. The core has none of its own but
`synthetic`, which makes up bars offline: every source of a vendor is a package like the one you write
here. In ten steps you start it from the
template of the community repository under your own login, point it at your vendor, check it
offline and share it. Everything that installs or removes a package is typed in a terminal (Linux
or macOS): the web page and the desktop app only show the command to copy, and the desktop app's
bundled build cannot load Python packages at all.

This guide uses `https://github.com/EquitySI/vth-community` as an example of the community
repository and `https://github.com/<you>/vth-community` as your fork of it. The contract is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.1, the commands are in
[`vth plugins`](../cli/14_plugins.md), and ids, releases and updates are in
[Publish, release and update](releases.md).

## 1. Get the repository

Fork the repository on GitHub, then:

```bash
git clone https://github.com/<you>/vth-community
cd vth-community
git switch -c <you>/acme
python3 -m venv .venv && . .venv/bin/activate
make install
```

`<you>` is your GitHub login in lower case. `make install` installs, in that environment, the core
the checks import, at the commit in `CORE_REVISION` (`VT_CORE_PATH=<a vth checkout> make
install-core` installs a checkout of yours instead). Type the `vth` commands of steps 7 and 8 where
`vth` runs.

## 2. Start from the template

The template is copied, never installed from `_template/`. `acme` is the slug: lower-case
letters, digits and hyphens.

```text
make new TYPE=dataset OWNER=<you> SLUG=acme
```

It makes the folder `dataset/<you>/acme` with the id and distribution name `<you>.acme`, the import
path `vth.community_<you>.acme` and the source id `<you>-acme`, and writes them everywhere the
template's example stood. Keep that source id: `synthetic` and the ids of the official packages
(`binance`, `dnse`, `yahoo`, `tradingview`, `okx`, `bybit`, `hyperliquid`, `dex` and `vietnam`) are
refused in any other package.

## 3. Fill the manifest

`dataset/<you>/acme/pyproject.toml` has the `[tool.vth]` table that `vth plugins install` shows
before it installs anything. Say what is true:

```toml
[tool.vth]
kind = "dataset"                     # "dataset" | "execution" | "connector"
contract_revision = 1
hosts = ["api.acme.com"]             # the hosts it contacts, lower case, no scheme
sends = "The symbols you download and the time range, to api.acme.com."
credentials = []                     # the fields it asks for, upper case
adjusted = false                     # true: prices adjusted for splits and dividends
modes = ["offline", "realtime"]      # history, and new bars while a dataset is followed
```

In the `[project]` table of the same file, name the files the package installs with its metadata:

```toml
license-files = ["LICENSE", "pyproject.toml"]
```

`adjusted` says whether the prices are adjusted for splits and dividends (`true`) or as traded
(`false`). Only a source declares it; `vth plugins install` accepts a source without it, but the
community checker refuses one (`MAN-ADJUSTED`), so every source you publish declares it.

`modes` says what your source can do. `offline` is loading history, which every source does. Add
`realtime` when a person may follow a dataset of yours, so that `vth serve` keeps it current; leave
it out when your vendor has no fresh bars. Write the same modes on the source class (step 4), and
say in `sends` that a followed dataset is asked for again and again.

`origins` is an optional list: the addresses your source sends as an `Origin` header and never
contacts, each written as `https://` and a host name, with no path. The install shows them as such,
so the reader does not take them for hosts.

**Keep the `license-files` line.** An installed package keeps its metadata but not its `[tool.vth]`
table; the line puts `pyproject.toml` beside the metadata, so vth can still read that your source has
`credentials = []`. Without it, vth counts your source as one that may need a login: everything works
on the main computer, but a download from your source never runs on a
[worker](../distributed_mode.md). The checker prints a note when a source without a login does not ship
the file.

`hosts` is a declaration the reader reviews, not a wall: vth does not compare it with what the code
does, and a package is arbitrary code that can open a socket itself. The build is setuptools alone
(`requires = ["setuptools>=77"]`); any other build is refused.

Name the same hosts on the source class, `hosts = ("api.acme.com",)`. `self.http` then refuses any
other host, and follows a redirect only to a host you named, so a wrong address fails at once
instead of reaching someone else.

## 4. Write the source

In `src/vth/community_<you>/acme/__init__.py` point `BASE` at your vendor, fill `markets` (an id, a
currency, an IANA time zone, the intervals) and write two methods:

* `plan(request)` splits a request into `Chunk`s, the progress unit.
* `fetch(chunk, request)` reads one chunk and returns `Bar`s. `Bar.end` is the **end** of the bar,
  in UTC, timezone-aware.

When the manifest's `modes` hold `realtime`, say how the new bars come:

```python
class AcmeSource(Source):
    modes = ("offline", "realtime")  # the default; ("offline",) for history only

    def poll_seconds(self, interval: str) -> float:
        return 60.0 if interval == "1m" else 300.0
```

`poll_seconds` is the wait between two polls of a followed dataset, from 15 to 300 seconds, for every
interval of your markets. The checker refuses a polled source without it (`CON-POLL`). A vendor that
pushes bars sets `streams = True` and writes `stream` instead.

Read the network only through `self.http`: it retries, spaces your requests by `min_delay`
(seconds between two requests of your source, also when a download shares one client among
several sources), reaches only your `hosts` and checks cancel. Return what the vendor sent; vth
sorts the bars, drops the ones still forming and writes the dataset. A source never writes a file.

When your `hosts` hold more than a download needs (a stream host, or one host per market), say what a
market's download contacts, so that a dataset recipe can name exactly those:

```python
    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        return ("api.acme.com",)
```

A pushed source opens its WebSocket with `open_socket`, never with the `websockets` library itself
(the checker reports the import, `HC-NET`). It opens `wss` addresses only, and only on your `hosts`:

```python
from vector_trading.extensions.contracts import StreamError, open_socket

link = open_socket(self, "wss://stream.acme.com/v1", origin=ORIGIN)
```

`ORIGIN` is one of your `origins`; leave the option out when the vendor asks for none. Raise
`StreamError` when the stream breaks: vth connects again, and ends the feed after five failures
in a row.

## 5. Write the tests and the README

`tests/test_contract.py` calls `check_source`, then loads the source over the vendor answers in
`tests/fixtures/check.json`, so nothing opens a connection. Add a case for each vendor answer you
handle: an empty chunk, an error, a symbol the vendor does not know.

The `request` of `check.json` takes its `start` and `end` as an ISO date or datetime, or relative
to the day the check runs: `today`, or `-<N>d` for N days before it (N from 1 to 3650), both at
00:00 UTC. Use them when the vendor refuses a window that is too old. The `responses` stay as you
recorded them: if your source drops the rows outside the window it asked for, recorded rows fall
out of a relative window as the days pass, so such a source keeps fixed dates.

`README.md` is the entry's listing and its page in the app. Its front matter, between two `---`
lines, has `kind`, `title`, `summary` (140 characters at most), `tags`, `license`, `support_url` and
`changelog`, one note for each version; it may also have a `cover` and up to six `screenshots`
(1280x720, each with an alt text), the plugin's own `repository` and its `former_names`. Below it
you write the description in markdown, with no HTML and only `https` links. A picture stands where
you write its markdown image, whose target is `assets/<file>`: a file directly in `assets/`, a still
PNG, JPEG (`.jpg`) or WebP, at most 12 of them, each at most 400 KB, 4,096 pixels a side and
9,000,000 pixels, and at most 3 MB for all pictures of the entry. Replace every
`vth-template-placeholder` of the template with your own text.

## 6. Run the checks

```text
make check TYPE=dataset ENTRY=dataset/<you>/acme
make build TYPE=dataset ENTRY=dataset/<you>/acme
```

`make check` runs the core's checker (entry, manifest, syntax, contract, hard-coded hosts and
orders, secrets) and the entry's tests; it fails on the placeholder rule (`ENT-PLACEHOLDER`) until
the summary and the description of `README.md` are your own. `make build` builds the package as
`vth plugins install` does and loads its entry point in a new process.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to your fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add dataset/<you>/acme && git commit -m "feat: acme data source" && git push -u origin <you>/acme
git rev-parse HEAD
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder dataset/<you>/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest (`kind`, `hosts`,
`sends`, `credentials`), installs nothing and exits 0.

## 8. Install it and list it

```text
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder dataset/<you>/acme --commit <commit>
vth plugins list
vth sources list
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_source` offline), and only then installs it. `list` shows the package as `ok` with the
source ids it provides, and `sources list` shows its markets. Restart `vth serve`, the desktop app
and running jobs to load it. `vth plugins remove <you>.acme` takes it out again.

## 9. Open the pull request

Open a pull request on the community repository with your folder `dataset/<you>/acme` and nothing
else: a pull request touches only folders of its author's login, and never `index.json`. The
reviewer reads the manifest first: `hosts` and `sends` must say what the code does, `credentials`
must list every field it asks for, no key is in a file, and the checks pass offline.

## 10. How others install it

On merge the catalog workflow adds version `0.1.0` to the root `index.json`, and a person installs
it by its id, at the latest version or the one they name:

```text
vth plugins install <you>.acme --dry-run
vth plugins install <you>.acme --version 0.1.0
vth plugins update <you>.acme
vth plugins remove <you>.acme
```

Nothing updates by itself: `update` is a command someone types. To release `0.2.0`, write the higher
version in `[project].version`, add its note under `changelog` in `README.md` and open a pull
request. No folder is copied: the code stays in `src/`, and a version is a commit. A released
version never changes, so `make check` refuses code that differs from the release of the version it
states (`ENT-RELEASED`) and a folder named like a version (`ENT-VERSION-FOLDER`) ([Publish, release
and update](releases.md)). Next: [your first execution algorithm](execution-algo.md), [your first
broker](broker.md), [your first JS plugin](js-plugin.md).

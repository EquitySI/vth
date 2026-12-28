# Your first broker

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

A broker is a Python connector: one class that signs in to a venue, reads the account and the
instruments, and submits and cancels orders. **A connector receives the credentials of the account
it trades**, so this is the kind of package to read before you install and to review before you
merge. In ten steps you start it from the template of the community repository under your own
login, replace its fake venue with yours, check it offline and share it. Installing, updating and
removing a package is typed in a terminal (Linux or macOS); the desktop app's bundled build cannot
load Python packages at all.

The template trades with no venue: it extends the core's in-memory fake and contacts no host, so
every contract test passes before you write a line. This guide uses
`https://github.com/EquitySI/vth-community` as an example of the community repository and
`https://github.com/<you>/vth-community` as your fork of it. The contract is
[Spec 33](../../specs/33_LIVE_CONNECTORS.md) and
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.4, the commands are
[`vth connectors`](../cli/11_connectors.md) and [`vth plugins`](../cli/14_plugins.md);
[Add a connector](../ADD_A_CONNECTOR.md) goes deeper into the venue side, and ids, releases and
updates are in [Publish, release and update](releases.md).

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
make new TYPE=connector OWNER=<you> SLUG=acme
```

It makes the folder `connector/<you>/acme` with the id and distribution name `<you>.acme`, the
import path `vth.community_<you>.acme` and the connector id `<you>-acme`, and writes them everywhere
the template's example stood.

## 3. Fill the manifest

`connector/<you>/acme/pyproject.toml` has the `[tool.vth]` table that `vth plugins install` shows
before it installs anything. Name every host and every credential field:

```toml
[tool.vth]
kind = "connector"
contract_revision = 2
hosts = ["api.acme.com"]
sends = "Signed order, cancel, balance and fill requests (symbols, sizes, prices, your account queries) to api.acme.com."
credentials = ["API_KEY", "API_SECRET"]
```

A connector serves one environment, under its own id: `<venue>` for real money, `<venue>-sandbox` for
the venue's test system ([Spec 34](../../specs/34_SANDBOX_LIVE_SPLIT.md) section 12). The core ships
neither: every venue connector is a plugin. `hosts` is
a declaration the reader reviews, not a wall: the connector class declares the same host (`hosts`,
`base_urls`) and the constructor refuses a base URL outside it, which stops honest mistakes, but a
package is arbitrary code that can open a socket itself. The build is setuptools alone
(`requires = ["setuptools>=77"]`); any other build is refused.

## 4. Write the connector

Change the base class of `VenueConnector` in `src/vth/community_<you>/acme/__init__.py` from
`FakeConnector` to `Connector` (imported from `vector_trading.extensions.contracts`) and write each
`async` method against the venue: `connect`, `close`, `auth`, `instruments`, `constraints`,
`account`, `submit`, `cancel`, `open_orders`, `fills_since`, `quote`, `doctor`. Declare `fields`
(the credential fields), `auth_steps`, `capabilities`, `hosts` and `base_urls`. Send every request
through the core's `Http` and `self.request_headers()`, make `submit` idempotent on
`client_order_id`, and never put a credential in a log line, an error or a file.

**Events, if your venue has a WebSocket (optional).** Without them the core polls, and everything works.
With them it reads an order or the account as soon as the venue says that it changed. You write the words and
open no socket: the core checks the host, connects, answers pings and connects again. Set
`supports_stream=True` in `capabilities`, name the host in `stream_hosts` and in the `hosts` of the manifest, and
write the four methods of `StreamsEvents`:

```python
from vector_trading.connectors.models import AccountChanged, OrdersChanged, StreamAnswer, StreamFault

stream_hosts = {Environment.LIVE: ("stream.acme.com",)}

def stream_url(self) -> str:
    return "wss://stream.acme.com/v1"

def stream_hello(self, now) -> list[str]:         # made anew for every connection: a new nonce
    return [self._signed_login(now)]

def stream_subscribe(self, symbols) -> list[str]:  # sent once the sign-in was accepted
    return ['{"op": "subscribe", "channel": "orders"}']

def stream_read(self, message) -> StreamAnswer:
    said = json.loads(message)
    if said["type"] == "welcome":
        return StreamAnswer(signed_in=True)
    if said["type"] == "login_refused":
        return StreamAnswer(fault=StreamFault.SIGN_IN_REFUSED)
    if said["type"] == "order":
        return StreamAnswer(events=(OrdersChanged(),))  # no quantity: the core reads the fills
    return StreamAnswer()
```

The core reads the manifest from the installed package, so the package ships it: add
`license-files = ["LICENSE", "pyproject.toml"]` to `[project]`. Without that line the stream is refused and the
account is polled. An event never carries a fill, and a message you cannot read may raise: it is counted and
skipped. [Spec 33](../../specs/33_LIVE_CONNECTORS.md) section 14.12 has the limits.

## 5. Write the tests and the README

`tests/test_contract.py` calls `check_connector` and subclasses `ConnectorContract`, the behaviours
every connector must show: idempotent submit, normalized statuses, errors, a masked secret in every
output. Point the contract's fixtures at a mock transport of your venue (`httpx.MockTransport`): no
test opens a connection.

Your class defines only the members that `CONTRACT_HOOKS` in `vector_trading/connectors/contract.py`
lists; fixtures and tests under names of your own are free:

- the fixtures `config`, `connector` and `transport`;
- `make_connector(config)`, which returns a second connector on a mock venue of its own. Without it,
  the behaviour about the base URL builds your class with no HTTP client;
- `credentials`, `bad_credentials` and `answers`, the inputs of the sign-in steps. Every value of
  `credentials` contains `ConnectorContract.secret_marker`;
- `foreign_cursor`, `unknown_symbol` and `echo_marker`, values of your venue;
- `sample_order` and `_fill_orders`, a valid order and orders that fill.

Any other member of `ConnectorContract` is a check of the core: a package that defines it again is
refused. A connector that serves `LIVE` alone needs no `SANDBOX` address and no override. This command
runs the behaviours and 1,000 submits against the connector you ship
([Spec 43](../../specs/43_LOGIC_PROOF.md) section 5.6), in the environment that has the core and what
your package imports:

```text
python -m vector_trading.extensions.logic --type connector --entry <folder>
```

It exits 0 when both rules hold, 1 when one is broken and 2 when one is not proved.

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
make check TYPE=connector ENTRY=connector/<you>/acme
make build TYPE=connector ENTRY=connector/<you>/acme
```

`make check` runs the core's checker (entry, manifest, syntax, contract, hard-coded hosts and
orders, secrets) and the entry's tests; it fails on the placeholder rule (`ENT-PLACEHOLDER`) until
the summary and the description of `README.md` are your own. `make build` builds the package as
`vth plugins install` does and loads its entry point in a new process.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to your fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add connector/<you>/acme && git commit -m "feat: acme broker" && git push -u origin <you>/acme
git rev-parse HEAD
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder connector/<you>/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest, installs nothing and
exits 0.

## 8. Install it and list it

```text
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder connector/<you>/acme --commit <commit>
vth plugins list
vth connectors list
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_connector` offline), and only then installs it. `list` shows the package as `ok` with
the `<id>:<ENVIRONMENT>` keys it provides, and `connectors list` shows the connector, its fields and
its auth steps. Restart `vth serve`, the desktop app and running jobs to load it. The live guard of
the connector service applies to your connector as to every other (`vth connectors add --help`).
`vth plugins remove <you>.acme` takes it out again.

## 9. Open the pull request

Open a pull request on the community repository with your folder `connector/<you>/acme` and nothing
else: a pull request touches only folders of its author's login, and never `index.json`. This is a
money path: the reviewer reads the connector line by line. `hosts` and `sends` must say what the
code does, `credentials` must list every field it asks for, no key is in a file, every contract
behaviour passes offline, and the connector has been tried against the venue's own test environment.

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
and update](releases.md)). Next: [your first data source](data-source.md), [your first execution
algorithm](execution-algo.md), [your first JS plugin](js-plugin.md).

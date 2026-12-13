# Your first broker

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

A broker is a Python connector: one class that signs in to a venue, reads the account and the
instruments, and submits and cancels orders. **A connector receives the credentials of the account
it trades**, so this is the kind of package to read before you install and to review before you
merge. In ten steps you copy the template of the community repository, replace its fake venue with
yours, test it offline and share it. Installing, updating and removing a package is typed in a
terminal (Linux or macOS); the desktop app's bundled build cannot load Python packages at all.

The template trades with no venue: it extends the core's in-memory fake and contacts no host, so
every contract test passes before you write a line. vth names no repository. This guide uses
`https://github.com/EquitySI/vth-community` as an example of a URL you type; use the repository your
team uses, or your own fork. The contract is [Spec 33](../../specs/33_LIVE_CONNECTORS.md) and
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.4, the commands are
[`vth connectors`](../cli/11_connectors.md) and [`vth plugins`](../cli/14_plugins.md);
[Add a connector](../ADD_A_CONNECTOR.md) goes deeper into the venue side.

## 1. Get the repository

```text
git clone https://github.com/EquitySI/vth-community
cd vth-community
git switch -c broker/acme
```

## 2. Copy the template

The template is copied, never installed from `_template/`.

```text
cp -r _template/broker broker/acme
mv broker/acme/src/vth_broker_example broker/acme/src/vth_broker_acme
cd broker/acme
```

## 3. Rename it

`acme` is your venue: lower-case letters, digits and hyphens. It becomes the folder `broker/acme`,
the package `vth_broker_acme`, the distribution `vth-broker-acme` and the connector id `acme`.

```text
sed -i 's/example/acme/g' pyproject.toml src/vth_broker_acme/__init__.py tests/test_package.py
```

On macOS write `sed -i ''` for `sed -i`.

## 4. Fill the manifest

`pyproject.toml` has the `[tool.vth]` table that `vth plugins install` shows before it installs
anything. Name every host and every credential field:

```toml
[tool.vth]
kind = "connector"
contract_revision = 2
hosts = ["api.acme.com"]
sends = "Signed order, cancel, balance and fill requests (symbols, sizes, prices, your account queries) to api.acme.com."
credentials = ["API_KEY", "API_SECRET"]
```

A community connector is the LIVE half of a venue, registered under the venue's own id; the core
ships the `<venue>-sandbox` halves ([Spec 34](../../specs/34_SANDBOX_LIVE_SPLIT.md) section 12).
`hosts` is a declaration the reader reviews, not a wall: the connector class declares the same
host (`hosts`, `base_urls`) and the constructor refuses a base URL outside it, which stops honest
mistakes, but a package is arbitrary code that can open a socket itself. The
build is setuptools alone (`requires = ["setuptools>=77"]`); any other build is refused.

## 5. Write the connector

Change the base class of `TemplateConnector` in `src/vth_broker_acme/__init__.py` from `FakeConnector` to
`Connector` (imported from `vector_trading.extensions.contracts`) and write each `async` method against
the venue: `connect`, `close`, `auth`, `instruments`, `constraints`, `account`, `submit`, `cancel`,
`open_orders`, `fills_since`, `quote`, `doctor`. Declare `fields` (the credential fields),
`auth_steps`, `capabilities`, `hosts` and `base_urls`. Use `httpx` (add it to `dependencies`), send
every request through `self.request_headers()`, make `submit` idempotent on `client_order_id`, and
never put a credential in a log line, an error or a file.

## 6. Run the conformance tests

Run them with the environment that runs `vth` active, so that `vector_trading` imports:

```text
python -m pytest
```

`tests/test_package.py` calls `check_connector` and subclasses `ConnectorContract`, the behaviours
every connector must show: idempotent submit, normalized statuses, errors, a masked secret in every
output. Point the contract's fixtures at a mock transport of your venue (`httpx.MockTransport`):
no test opens a connection.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to a fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add . && git commit -m "feat: acme broker" && git push -u origin broker/acme
git rev-parse HEAD
vth plugins install vth-broker-acme --url https://github.com/<you>/vth-community --folder broker/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest, installs nothing and
exits 0. `--path <folder>` is not an option here: it works for the two catalog packages only
(`vector-trading-connectors`, `vector-trading-exec`).

## 8. Install it and list it

```text
vth plugins install vth-broker-acme --url https://github.com/<you>/vth-community --folder broker/acme --commit <commit>
vth plugins list
vth connectors list
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_connector` offline), and only then installs it. `list` shows the package as `ok` with
the `<id>:<ENVIRONMENT>` keys it provides, and `connectors list` shows the connector, its fields and
its auth steps. Restart `vth serve`, the desktop app and running jobs to load it. The live guard of the
connector service applies to your connector as to every other (`vth connectors add --help`).

## 9. Open the pull request

Open a pull request on the community repository with your folder `broker/acme` and nothing else.
This is a money path: the reviewer reads the connector line by line. `hosts` and `sends` must say
what the code does, `credentials` must list every field it asks for, no key is in a file, every
contract behaviour passes offline, and the connector has been tried against the venue's own test
environment, with the core's sandbox half beside it.

## 10. How others install it

Once merged, a person types the repository URL, reads the manifest, and pins the commit they
reviewed:

```text
vth plugins install vth-broker-acme --url https://github.com/EquitySI/vth-community --folder broker/acme --dry-run
vth plugins install vth-broker-acme --url https://github.com/EquitySI/vth-community --folder broker/acme --commit <commit>
vth plugins update vth-broker-acme
vth plugins remove vth-broker-acme
```

Nothing updates by itself: `update` is a command someone types. Next: [your first data
source](data-source.md), [your first execution algorithm](execution-algo.md), [your first JS
plugin](js-plugin.md).

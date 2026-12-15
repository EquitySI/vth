# Your first data source

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

A data source is a Python class that reads bars from a vendor. In ten steps you copy the template of
the community repository, point it at your vendor, test it offline and share it. Everything that
installs or removes a package is typed in a terminal (Linux or macOS): the web page and the
desktop app only show the command to copy, and the desktop app's bundled build cannot load Python
packages at all.

vth names no repository. This guide uses `https://github.com/EquitySI/vth-community` as an example
of a URL you type; use the repository your team uses, or your own fork. The contract is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.1, the commands are in
[`vth plugins`](../cli/14_plugins.md).

## 1. Get the repository

```text
git clone https://github.com/EquitySI/vth-community
cd vth-community
git switch -c data/acme
```

## 2. Copy the template

The template is copied, never installed from `_template/`.

```text
cp -r _template/data data/acme
mv data/acme/src/vth_data_example data/acme/src/vth_data_acme
cd data/acme
```

## 3. Rename it

`acme` is your name: lower-case letters, digits and hyphens. It becomes the folder `data/acme`, the
package `vth_data_acme`, the distribution `vth-data-acme` and the source id `acme`.

```text
sed -i 's/example/acme/g' pyproject.toml src/vth_data_acme/__init__.py tests/test_package.py
```

On macOS write `sed -i ''` for `sed -i`.

## 4. Fill the manifest

`pyproject.toml` has the `[tool.vth]` table that `vth plugins install` shows before it installs
anything. Say what is true:

```toml
[tool.vth]
kind = "source"                      # "source" | "execution" | "connector"
contract_revision = 1
hosts = ["api.acme.com"]             # the hosts it contacts, lower case, no scheme
sends = "The symbols you download and the time range, to api.acme.com."
credentials = []                     # the fields it asks for, upper case
adjusted = false                     # true: prices adjusted for splits and dividends
```

`adjusted` says whether the prices are adjusted for splits and dividends (`true`) or as traded
(`false`). Only a source declares it; `vth plugins install` accepts a source without it, but the
community checker refuses one (`MAN-ADJUSTED`), so every source you publish declares it.

`hosts` is a declaration the reader reviews, not a wall: vth does not compare it with what the code
does, and a package is arbitrary code that can open a socket itself. The build is setuptools alone
(`requires = ["setuptools>=77"]`); any other build is refused.

## 5. Write the source

In `src/vth_data_acme/__init__.py` fill `markets` (an id, a currency, an IANA time zone, the
intervals) and write two methods:

* `plan(request)` splits a request into `Chunk`s, the progress unit.
* `fetch(chunk, request)` reads one chunk and returns `Bar`s. `Bar.end` is the **end** of the bar,
  in UTC, timezone-aware.

Read the network only through `self.http`: it retries, spaces requests and checks cancel. Return
what the vendor sent; vth sorts the bars, drops the ones still forming and writes the dataset. A
source never writes a file.

## 6. Run the conformance test

Run it with the environment that runs `vth` active, so that `vector_trading` imports:

```text
python -m pytest
```

`tests/test_package.py` calls `check_source` twice: once on the class, and once with a mock
transport it builds, so that `load` runs and the frame it returns is checked. Nothing opens a
connection. Add a test for each vendor answer you handle: an empty chunk, an error, a symbol the
vendor does not know.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to a fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add . && git commit -m "feat: acme data source" && git push -u origin data/acme
git rev-parse HEAD
vth plugins install vth-data-acme --url https://github.com/<you>/vth-community --folder data/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest (`kind`, `hosts`,
`sends`, `credentials`), installs nothing and exits 0. `--path <folder>` is not an option here: it
works for the two catalog packages only (`vector-trading-connectors`, `vector-trading-exec`).

## 8. Install it and list it

```text
vth plugins install vth-data-acme --url https://github.com/<you>/vth-community --folder data/acme --commit <commit>
vth plugins list
vth sources list
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_source` offline), and only then installs it. `list` shows the package as `ok` with the
source ids it provides, and `sources list` shows its markets. Restart `vth serve`, the desktop
app and running jobs to load it.

## 9. Open the pull request

Open a pull request on the community repository with your folder `data/acme` and nothing else. The
reviewer reads the manifest first: `hosts` and `sends` must say what the code does, `credentials`
must list every field it asks for, no key is in a file, and the tests pass offline.

## 10. How others install it

Once merged, a person types the repository URL, reads the manifest, and pins the commit they
reviewed:

```text
vth plugins install vth-data-acme --url https://github.com/EquitySI/vth-community --folder data/acme --dry-run
vth plugins install vth-data-acme --url https://github.com/EquitySI/vth-community --folder data/acme --commit <commit>
vth plugins update vth-data-acme
vth plugins remove vth-data-acme
```

Nothing updates by itself: `update` is a command someone types. Next: [your first execution
algorithm](execution-algo.md), [your first broker](broker.md), [your first JS plugin](js-plugin.md).

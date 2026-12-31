# Your first execution algorithm

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

An execution algorithm decides how one parent order becomes child orders: how many, how large and
when. It is a pure Python class: it reads a snapshot and returns one decision, and the runtime
sends the child. In ten steps you start it from the template of the community repository under
your own login, write your own slicing, check it offline and share it. Installing, updating and
removing a package is typed in a terminal (Linux or macOS); the desktop app's bundled build cannot
load Python packages at all.

This guide uses `https://github.com/EquitySI/vth-community` as an example of the community
repository and `https://github.com/<you>/vth-community` as your fork of it. The contract is
[Spec 35](../../specs/35_EXECUTION_MODEL.md) section 12 and
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.3, the run command is
[`vth exec run`](../cli/13_exec.md), the package commands are [`vth plugins`](../cli/14_plugins.md),
and ids, releases and updates are in [Publish, release and update](releases.md).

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
make new TYPE=execution OWNER=<you> SLUG=acme
```

It makes the folder `execution/<you>/acme` with the id and distribution name `<you>.acme`, the
import path `vth.community_<you>.acme` and the algorithm name `<you>-acme`, the name you pass to
`--algo`. The names of the built-in algorithms, `market` and `limit`, are refused, and so are `twap`,
`vwap` and `best-bid-ask`, which belong to the plugins `equitysi/twap`, `equitysi/vwap` and
`equitysi/best-bid-ask`. So is a name that another installed package has: then neither of the two runs.

## 3. Check the manifest

An algorithm contacts no host, sends nothing and takes no credential, and the manifest in
`execution/<you>/acme/pyproject.toml` says so; `vth plugins install` refuses an execution manifest
that lists a host or a credential:

```toml
[tool.vth]
kind = "execution"
contract_revision = 1
hosts = []
sends = "Nothing."
credentials = []
```

The build is setuptools alone (`requires = ["setuptools>=77"]`); any other build is refused.

## 4. Write validate, plan and decide

In `src/vth/community_<you>/acme/__init__.py` the algorithm has three methods and four attributes
(`name`, `version`, `options_schema`, `contract_revision`):

* `validate(parent, constraints)` refuses a parent you cannot plan, with `ExecutionParam` naming
  the field.
* `plan(parent, constraints)` returns every `Slice` up front, deterministically, summing to the
  parent quantity.
* `decide(snapshot, state)` returns exactly one of `Send`, `Wait`, `Finish` or `Refuse`.

Import what you need from `vector_trading.services.execution`: the models, `Constraints`, `Side`, and the
helpers that the core and its official plugins use, such as `check_parent` (the quantity, the price and the window of the
parent), `grid` (the due times) and `standard_slices` (equal slices, the rest on the last).

When your child prices come from the bid or the ask, declare it:

```python
class AcmeAlgo:
    needs_touch = True
```

The runtime then refuses to go on without a fresh quote (`EXEC_NO_QUOTE`), so `decide` can rely on
`snapshot.quote`. A plan with a touch price (`TOUCH_JOIN`, `TOUCH_TAKE`, `TOUCH_CLAMPED`) without that line
is refused before anything is sent.

An algorithm is pure: no clock (read `snapshot.at`), no connection, no file. The core's lint refuses
an import of `vector_trading.connectors`, `httpx`, `socket`, `time` or `random` and any `.now()`.

### Contract revision 2: one step at a time

An [execution profile](execution-profile.md) says how an order is worked: its hours, its pace, its price and its sizes. An
algorithm that can follow one is of contract revision 2. It keeps the three methods above and adds a fourth pure one,
`next_step(view)`, and both the class and `[tool.vth]` say `contract_revision = 2`. No run calls `next_step` yet, and
an algorithm of revision 1 stays valid and needs no change.

`next_step` returns exactly one step: `Place` an order, `TakeBack` an own open order, `Wait` until a time, or `Finish`. For
an even pace the whole answer is there:

```python
from vector_trading.services.execution import Step, StepView, follow


class AcmeAlgo:
    contract_revision = 2

    def next_step(self, view: StepView) -> Step:
        return follow(view)
```

`follow(view, curve)` takes the weight of each of the `view.slices` slices, whole numbers or `Decimal`, for a pace that is not
even. To write a step of your own, read the [`StepView`](../../specs/44_EXECUTION_PROFILES.md): `view.may_place` is
the largest order that may go out now and `view.smallest` the smallest one that the venue takes, `view.passive_price`
and `view.cross_price` are the prices within the limit of the order, and `view.next_at` is the next time with something new.

The core works out the hours, what is due and the largest order by itself, and asks its hard rules again for your
answer. One that asks for more, waits for a time that is over or raises is refused with its reason and sends nothing.

```text
python -m vector_trading.extensions.logic --type execution --entry execution/<you>/acme
```

This check draws runs, among them lunch breaks, pauses, lost orders and old quotes, and shows the first step that breaks `PKG-EXE-R4`, or a
run that does not place the whole order (`PKG-EXE-R5`).

## 5. Write the tests and the README

`tests/test_contract.py` calls `check_algo` (the checks of Spec 35 section 12 and the lint) and runs
the algorithm over scripted snapshots with `run_algo`: no market, no connector, no clock. Add a
case for each refusal and each decision you return.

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
make check TYPE=execution ENTRY=execution/<you>/acme
make build TYPE=execution ENTRY=execution/<you>/acme
```

`make check` runs the core's checker (entry, manifest, syntax, contract, hard-coded hosts and
orders, secrets) and the entry's tests; it fails on the placeholder rule (`ENT-PLACEHOLDER`) until
the summary and the description of `README.md` are your own. `make build` builds the package as
`vth plugins install` does and loads its entry point in a new process.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to your fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add execution/<you>/acme && git commit -m "feat: acme execution algorithm" && git push -u origin <you>/acme
git rev-parse HEAD
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder execution/<you>/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest, installs nothing and
exits 0.

## 8. Install it and list it

```text
vth plugins install <you>.acme --url https://github.com/<you>/vth-community --folder execution/<you>/acme --commit <commit>
vth plugins list
vth exec run --help
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_algo` offline), and only then installs it. `list` shows the package as `ok` with the
algorithm names it provides. Restart `vth serve`, the desktop app and running jobs to load a new
package, then pass `--algo <you>-acme` to `vth exec run`: it is a dry run unless you add `--live`,
and [`vth exec run`](../cli/13_exec.md) shows how to run one against a fake account.
`vth plugins remove <you>.acme` takes it out again.

## 9. Open the pull request

Open a pull request on the community repository with your folder `execution/<you>/acme` and nothing
else: a pull request touches only folders of its author's login, and never `index.json`. The
reviewer reads the algorithm: the plan sums to the parent, `decide` is deterministic, the checks
pass offline.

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
and update](releases.md)). Next: [your first data source](data-source.md), [your first
broker](broker.md), [your first JS plugin](js-plugin.md).

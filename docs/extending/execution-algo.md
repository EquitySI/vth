# Your first execution algorithm

**Install only from a repository you trust: a package is code that runs with your rights, and its hosts are a declaration to review, not a wall.**

An execution algorithm decides how one parent order becomes child orders: how many, how large and
when. It is a pure Python class: it reads a snapshot and returns one decision, and the runtime
sends the child. In ten steps you copy the template of the community repository, write your own
slicing, test it offline and share it. Installing, updating and removing a package is typed in a
terminal (Linux or macOS); the desktop app's bundled build cannot load Python packages at all.

vth names no repository. This guide uses `https://github.com/EquitySI/vth-community` as an example
of a URL you type; use the repository your team uses, or your own fork. The contract is
[Spec 35](../../specs/35_EXECUTION_MODEL.md) section 12 and
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 2.3, the run command is
[`vth exec run`](../cli/13_exec.md), the package commands are [`vth plugins`](../cli/14_plugins.md).

## 1. Get the repository

```text
git clone https://github.com/EquitySI/vth-community
cd vth-community
git switch -c execution/acme
```

## 2. Copy the template

The template is copied, never installed from `_template/`.

```text
cp -r _template/execution execution/acme
mv execution/acme/src/vth_exec_example execution/acme/src/vth_exec_acme
cd execution/acme
```

## 3. Rename it

`acme` is your name: lower-case letters, digits and hyphens. It becomes the folder
`execution/acme`, the package `vth_exec_acme`, the distribution `vth-exec-acme` and the algorithm
name you pass to `--algo`. A name of a built-in algorithm (`market`, `limit`, `best-bid-ask`,
`twap`, `vwap`) is refused.

```text
sed -i 's/example/acme/g' pyproject.toml src/vth_exec_acme/__init__.py src/vth_exec_acme/algo.py tests/test_package.py
```

On macOS write `sed -i ''` for `sed -i`.

## 4. Check the manifest

An algorithm contacts no host, sends nothing and takes no credential, and the manifest says so;
`vth plugins install` refuses an execution manifest that lists a host or a credential:

```toml
[tool.vth]
kind = "execution"
contract_revision = 1
hosts = []
sends = "Nothing."
credentials = []
```

The build is setuptools alone (`requires = ["setuptools>=77"]`); any other build is refused.

## 5. Write validate, plan and decide

In `src/vth_exec_acme/algo.py` the algorithm has three methods and four attributes (`name`,
`version`, `options_schema`, `contract_revision`):

* `validate(parent, constraints)` refuses a parent you cannot plan, with `ExecutionParam` naming
  the field.
* `plan(parent, constraints)` returns every `Slice` up front, deterministically, summing to the
  parent quantity.
* `decide(snapshot, state)` returns exactly one of `Send`, `Wait`, `Finish` or `Refuse`.

An algorithm is pure: no clock (read `snapshot.at`), no connection, no file. The core's lint refuses
an import of `vector_trading.connectors`, `httpx`, `socket`, `time` or `random` and any `.now()`.

## 6. Run the conformance test

Run it with the environment that runs `vth` active, so that `vector_trading` imports:

```text
python -m pytest
```

`tests/test_package.py` calls `check_algo` (the checks of Spec 35 section 12 and the lint) and runs
the algorithm over scripted snapshots with `run_algo`: no market, no connector, no clock. Add a
case for each refusal and each decision you return.

## 7. Push it and see what vth would show

The install reads a git repository by its https URL, so commit, push your branch to a fork, and
give vth the commit you pushed (without `--commit` it takes the default branch):

```text
git add . && git commit -m "feat: acme execution algorithm" && git push -u origin execution/acme
git rev-parse HEAD
vth plugins install vth-exec-acme --url https://github.com/<you>/vth-community --folder execution/acme --commit <commit> --dry-run
```

`--dry-run` prints the source, the exact commit, the folder and the manifest, installs nothing and
exits 0. `--path <folder>` is not an option here: it works for the two catalog packages only
(`vector-trading-connectors`, `vector-trading-exec`).

## 8. Install it and list it

```text
vth plugins install vth-exec-acme --url https://github.com/<you>/vth-community --folder execution/acme --commit <commit>
vth plugins list
vth exec run --help
```

The install builds the package in a stage, checks it in a new process (it loads the entry point and
runs `check_algo` offline), and only then installs it. `list` shows the package as `ok` with the
algorithm names it provides. Restart `vth serve`, the desktop app and running jobs to load a new
package, then pass `--algo acme` to `vth exec run`: it is a dry run unless you add `--live`, and
[`vth exec run`](../cli/13_exec.md) shows how to run one against a fake account.

## 9. Open the pull request

Open a pull request on the community repository with your folder `execution/acme` and nothing
else. The reviewer reads the algorithm: the plan sums to the parent, `decide` is deterministic,
the tests pass offline, `check_algo` passes.

## 10. How others install it

Once merged, a person types the repository URL, reads the manifest, and pins the commit they
reviewed:

```text
vth plugins install vth-exec-acme --url https://github.com/EquitySI/vth-community --folder execution/acme --dry-run
vth plugins install vth-exec-acme --url https://github.com/EquitySI/vth-community --folder execution/acme --commit <commit>
vth plugins update vth-exec-acme
vth plugins remove vth-exec-acme
```

Nothing updates by itself: `update` is a command someone types. Next: [your first data
source](data-source.md), [your first broker](broker.md), [your first JS plugin](js-plugin.md).

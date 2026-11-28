# Spec 18: Agent Skill and Setup Script

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Setup script in M0. Skill in M3 (it documents commands that must exist first). |
| **Owner lane** | DOC |
| **Code** | `setup.sh`, `skills/vector-trading/SKILL.md`, `README.md` |
| **Depends on** | [13 CLI](13_CLI.md), [11 Alphas](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

## 1. Purpose

Two things make the first hour with the project smooth:

1. **`setup.sh`**: one command that leaves a new machine with a working environment, a sample data
   file and a `pbt` command.
2. **An agent skill**: a short instruction file that teaches an AI coding agent how to write a
   correct alpha and how to drive the CLI, so that an agent can do research without reading the
   whole spec set.

## 2. `setup.sh`

### 2.1 Behaviour

```bash
bash setup.sh                    # core + dev tools
bash setup.sh --no-dev           # core only
bash setup.sh --with reference   # extra dependency groups (dev, reference)
bash setup.sh --link-cli         # also link vth into ~/.local/bin
bash setup.sh --link-skill DIR   # also link the skill into an agent's skills directory
```

| Step | Action | Notes |
|---|---|---|
| 1 | Check Python `>= 3.11` and the Rust toolchain (`rustc`, `cargo`, `maturin`) | Clear message with the found version, and how to install Rust (`rustup`) and maturin, otherwise |
| 2 | Create `.venv` if no virtual environment is active | Uses `uv venv` when `uv` is installed, else `python -m venv` |
| 3 | Build and install the package in editable mode | `maturin develop` (compiles the Rust workspace into `vector_trading._core` and installs the `vth` launcher), or `pip install -e ".[dev]"` (maturin is the build backend); extra dependency groups per `--with` (`--with reference`) |
| 4 | Create working directories | `data/`, `alphas/`, `profiles/`, `experiments/` |
| 5 | Generate the sample panel if missing | `vth data sample sample_panel --seed 7` writes `data/sample_panel.parquet`; skipped when that file exists |
| 6 | Smoke test | `vth version`, `vth data validate sample_panel`, `vth backtest -a sample_momentum -d sample_panel --no-save --json` must exit 0 |
| 7 | Optional links | Only with the flags above |
| 8 | Print next steps | Three example commands |

### 2.2 Rules

- **Nothing is written outside the repository unless a `--link-*` flag is given.** The default run
  does not touch the home directory. Steps 5 and 6 run `vth` with `VT_HOME` set to the repository
  and without `VT_DATA_DIR`, `VT_ALPHAS_DIR`, `VT_PROFILES_DIR` and `VT_DB_PATH`, so the sample
  lands in `data/` and the smoke test uses the repository's `alphas/`.
- The script is idempotent: running it twice changes nothing the second time.
- Every step prints one line. A failing step prints the command that failed and stops with a
  non-zero exit code.
- `--link-skill DIR` creates `DIR/vector-trading` as a symbolic link to `skills/vector-trading`.
  The directory depends on the agent tool; the README lists the usual locations. The script does
  not guess.
- No network access is needed after the dependencies are installed.

## 3. The agent skill (`skills/vector-trading/SKILL.md`)

### 3.1 Format

A Markdown file with YAML front matter:

```markdown
---
name: vector-trading
description: Write, check, backtest and optimize trading alphas with the vth command of Vector
  Trading Harness. Use when asked to create a strategy, test an idea on historical bars, sweep
  parameters, or inspect stored runs.
---
```

Length target: under 250 lines. An agent reads it on every use, so it must be short and exact.

### 3.2 Required content

| Section | What it must say |
|---|---|
| Workflow | The five steps: inspect data, write the alpha, `vth check`, `vth backtest`, `vth optimize`, then read results with `vth runs show`. Read the default text output; add `--json` only when a program must parse it. Datasets: `vth data list`, `vth data show`, `vth data download`, `vth data refresh` (the last two use the network: the skill names them in prose and runs them only when the user asks). |
| Alpha rules | One alpha per file named after the alpha; allowed imports; signature with typed defaults; return a Series from `df`; no whole-column statistics; no loops |
| Semantics in three lines | Time-axis methods run per symbol; `ta.cs_*` runs per datetime; output is a raw weight and the platform scales it |
| Patterns | Short code for: selection (`cs_top_n`), filter with `where`, entry/exit with `ts_latch`, long/short with `cs_demean` + `cs_scale`, reading a benchmark with `ta.ref` |
| Mistakes to avoid | The table in [Spec 06](06_CAUSALITY_AND_PARITY.md), section 5 |
| Choosing a profile | One line per built-in profile: market, account model, whether shorts are possible |
| Reading results | Which fields matter in `vt.backtest.v1` and `vt.optimize.v1`; always report test metrics next to train metrics; quote the overfitting warning when present |
| Error handling | The exit codes and the `error.code` values of [Spec 13](13_CLI.md) section 3.4, and what to do for each (for example `LOOKAHEAD`: fix the alpha, never skip the check) |
| Honesty rules | Never present in-sample results as expected performance; state the assumptions block; say when a result rests on few trades |

### 3.3 Things the skill must not do

- Name a flag that skips a check or a confirmation: not even to forbid it. The test refuses
  `--no-check`, `--unsafe-imports`, `--i-understand-live-risk`, `--yes`, `--force` and `--live`.
- Teach a command that places an order, uses a live venue or an account, starts a server, or
  shows a credential or a token. The skill covers research on stored bars.
- Contain example performance numbers or other result-like numbers.
- Repeat the operator catalog. It points to `vth ta list` instead.
- Use the old command name.

### 3.4 Keeping it true

A test (`tests/python/test_skill.py`), run by `make check`, reads `SKILL.md` as it is:

- Every fenced `bash` block holds exactly one `vth` command: no prefix, continuation line, second
  command or shell operator. The test runs them in file order through the Typer app, in a
  temporary home with the sample panel (`vth data sample sample_panel --seed 7`) and the skill's
  strategy files, and each must exit 0. `RUN_ID` stands for the newest stored run.
- A `bash` block may hold only a local, short command from the test's list; a command the skill
  names in prose but the test never runs (`vth data download` and `vth data refresh`: they use
  the network) is listed in the test with its reason. Every inline `vth` command must name an
  existing command and its existing options.
- Every fenced `python` block is a strategy file whose first line is `# alphas/<name>.py`; it must
  import, register exactly the alpha `<name>`, lint without errors and pass `vth check` on the
  sample panel. No other fence language is allowed.
- It checks the front matter, the length, the sections of 3.2 in order, the built-in profiles and
  the error codes against the code, and the rules of 3.3.
- Any connection that is not loopback fails the test, and no command may write into the
  repository.

If the CLI changes and the skill is not updated, CI fails.

## 4. Example agent session (illustrative)

```text
User: Test a mean-reversion idea on the sample stocks and find a reasonable window.

Agent:
  1. pbt data inspect data/sample_crypto_panel.parquet
  2. writes alphas/bollinger_reversion.py
  3. pbt alphas lint alphas/bollinger_reversion.py
  4. pbt check -a bollinger_reversion                  -> prefix PASS, lookback 64
  5. pbt backtest -a bollinger_reversion --compare     -> reads metrics and assumptions
  6. pbt optimize -a bollinger_reversion -g "window=[15,20,25,30]" -g "k=[1.5,2.0,2.5]"
  7. reports: best training parameters, their test-period metrics, the rank correlation,
     and the overfitting warning if the CLI printed one
```

## 5. README requirements

The README is the entry point for people. It must contain, in this order:

1. One paragraph: what the project is.
2. Quick start: `bash setup.sh`, then three commands.
3. A complete small alpha file.
4. A table of built-in market profiles.
5. A link to `specs/00_INDEX.md`.
6. Limits and non-goals in five lines ([Spec 01](01_OVERVIEW_AND_SCOPE.md), section 4.3).
7. License.

It must not contain performance claims, comparisons with other products, or example results that
look like real performance.

## 6. Acceptance checklist

- [ ] On a clean machine with Python 3.11, `bash setup.sh` finishes with exit code 0 and `pbt backtest -a sample_momentum` works.
- [ ] A second run of `setup.sh` reports every step as already done.
- [ ] Without `--link-*` flags, no file outside the repository is created or changed (test in a container with a read-only home directory).
- [ ] `SKILL.md` is under 250 lines and contains every section in 3.2.
- [ ] `tests/integration/test_skill.py` passes.
- [ ] The README sections exist in the required order and every command in it runs.

## 7. Tasks

`DOC-01` to `DOC-06` on the [task board](23_TASK_BOARD.md).

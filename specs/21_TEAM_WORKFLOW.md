# Spec 21: Team Workflow and Parallel Development

| | |
|---|---|
| **Status** | Ready |
| **Audience** | Project manager, lane leads, every developer (human or AI) |
| **Related** | [19 Coding rules](19_CODING_RULES.md), [20 Testing](20_TESTING_AND_QUALITY.md), [22 Roadmap](22_ROADMAP_AND_MILESTONES.md), [23 Task board](23_TASK_BOARD.md) |

---

## 1. The idea in one paragraph

The project is split into **lanes**. A lane owns a set of files and one or two specs. Lanes meet
only at **contracts** that are frozen early ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)). A developer
takes one **task** from the board; a task names the files it may change. Because two open tasks
almost never name the same file, many people and many AI agents can work at the same time and
merges stay clean.

## 2. Roles

| Role | Responsibility |
|---|---|
| **Project manager (PM)** | Orders the board, assigns tasks, answers open questions in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md), accepts milestones |
| **Lane lead** | Owns the lane's spec and files, reviews every pull request touching them, keeps the lane's tasks well-defined. One person may lead several lanes. |
| **Developer** | Human or AI agent. Takes one task at a time, delivers a pull request that meets the definition of done. |
| **QA** | Maintains fixtures, invariants and CI; runs milestone acceptance |

## 3. Lanes and file ownership

A file belongs to exactly one lane. Tests belong to the lane of the module they test. This table is
mirrored in `.github/CODEOWNERS` (task `FND-01`).

| Lane | Name | Owns (paths relative to the repository root; `vt-x` means `crates/vt-x/src/`) | Spec | Parallel capacity |
|---|---|---|---|---|
| `FND` | Foundation | `vt-core/{error,types,schema,progress}.rs`, `vector_trading/__init__.py` and its stubs' structure, `pyproject.toml`, `.github/`, `Makefile`, `tests/python/conftest.py`, the `vt-testkit` fixtures crate | 02, 03, 19 | 1 to 2 |
| `RS` | Rust workspace and binding | `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml`, `deny.toml`, each crate's `Cargo.toml` and `lib.rs`, `vt-py/{lib,errors,cli}.rs`, `vt-core/rng.rs`, `crates/{vt-core,vt-frame}/tests/purity.rs`, `vector_trading/_core.pyi` generation and stub tests | 25 | 2 |
| `SER` | Series API | `vt-frame/{series,rolling,dataframe,causality}.rs`, `vt-py/{series,dataframe}.rs` | 04 | 2 |
| `TA` | Operators | `vt-frame/ta/**`, `vt-frame/kernels/**`, `vt-py/ta.rs` | 05 | up to 6 (one per module file) |
| `PRF` | Profiles | `vt-core/{profile,calendar,rules}.rs`, `vt-core/profiles/*.yaml`, `vt-io/{profile_loader,instruments}.rs`, `vector_trading/cli/commands/profiles.py`, repository `profiles/` | 07 | 2 |
| `ACC` | Simulated account | `vt-core/{account,sim_account,reconciler}.rs` | 08 | 3 |
| `RSK` | Risk | `vt-core/risk/**`, `vt-core/weights.rs` | 09 | 2 |
| `ENG` | Engine | `vt-core/sim/**`, `vt-core/metrics.rs`, `vector_trading/services/{backtest,compare,check}.py` | 06, 10 | 3 |
| `REG` | Registry and alphas | `vector_trading/host/**`, `vt-py/host.rs`, `vector_trading/cli/commands/alphas.py`, repository `alphas/` | 11 | 2 |
| `OPT` | Optimize and store | `vt-core/optimize/**`, `vector_trading/services/optimize.py`, `vt-io/store/**`, `vt-io/migrations/`, `vector_trading/cli/commands/runs.py` and the `optimize` command of `vector_trading/cli/commands/backtests.py`, repository `experiments/` | 12 | 3 |
| `CLI` | Command line | `vector_trading/cli/{main,runner,render}.py`, `vector_trading/cli/schemas/`, `vector_trading/cli/commands/{backtests,core,common}.py` | 13 | 2 |
| `DAT` | Data | `vt-core/{panel,sample}.rs`, `vt-io/{files,loader,fingerprint,catalog,config_files}.rs`, `vt-io/binance/{client,fetch}.rs`, `vector_trading/cli/commands/data.py`, repository `data/` | 14 | 2 |
| `LIV` | Paper trading and feeds | `vt-core/paper/**`, `vector_trading/services/paper.py`, `vt-io/{binance/stream,paper_state}.rs`, `vector_trading/cli/commands/paper.py` | 15 | 3 |
| `WEB` | Web UI | repository `web/`, the `ui` command of `vector_trading/cli/commands/serve.py` | 16 | 4 |
| `TUI` | Terminal UI | `apps/tui/**`, the `tui` command of `vector_trading/cli/commands/serve.py` | 17 | 1 |
| `DOC` | Docs and setup | `README.md`, `setup.sh`, `skills/`, `docs/`, `CHANGELOG.md` | 18 | 1 |
| `QA` | Quality | `crates/*/tests/invariants.rs`, `crates/*/benches/`, `tests/python/` (except host tests of REG), `tests/golden/` tooling, `scripts/` | 20 | 1 to 2 |

"Parallel capacity" is how many developers can work in the lane at once without sharing a file.

### 3.1 Hot files

These files are read by everyone and would cause conflicts if many people edited them. They have
stricter rules.

| File | Rule |
|---|---|
| `vector_trading/__init__.py`, `vt-core/src/{error,types,schema}.rs` | FND only. Exports and types are fixed at the M0 freeze. |
| `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml`, `deny.toml`, each crate's `Cargo.toml` and `lib.rs`, `vt-py/src/lib.rs` | RS only. A lane that needs a crate, a feature or a new Python-visible name says so in its pull request. A change to the Python-visible API ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 6) gets the review of a contract change. |
| `pyproject.toml` | FND and RS. |
| `vector_trading/cli/main.py`, `vector_trading/cli/runner.py` | CLI lead only. Command modules register their commands with `cmd`; `main.py` gains one import line per new command group. |
| `vt-frame/src/ta/mod.rs` | TA lead only. Operators register themselves. |
| `tests/python/conftest.py`, `vt-testkit` | FND and QA. A lane that needs a new shared fixture asks QA; lane-private fixtures live in the lane's own test module. |
| `specs/03_*.md` and `specs/25_*.md` section 6 | Changes only through a contract change request. |
| `specs/23_TASK_BOARD.md` | The history of the first plan ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)): nobody ticks it or adds tasks to it. New work is a GitHub issue. |
| `CHANGELOG.md` | Not edited by hand in feature pull requests; generated from commit messages at release. |

## 4. How conflicts are avoided by design

| Technique | Where it is used |
|---|---|
| **New file instead of shared edit** | One alpha per file, one profile per YAML file, one command group per `cmd_*.py`, one operator family per module, one migration per SQL file, one test file per source module |
| **Automatic discovery instead of a central list** | CLI command modules, `ta` operators (decorator), alphas (directory scan), profiles (directory scan), metrics (registry) |
| **Contracts frozen before parallel work** | M0 ends with the freeze of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md): types, protocols, config field names, error classes, public exports |
| **Stubs first** | M0 creates every module with signatures and `NotImplementedError`, plus fakes in `tests/fixtures/fakes.py`. A lane builds against the fakes of the layer below and does not wait for it. |
| **File ownership** | Section 3 and CODEOWNERS |
| **No drive-by changes** | [Spec 19](19_CODING_RULES.md), section 13 |
| **Formatter decides style** | No style diffs, ever |
| **Small pull requests** | Target under 400 changed lines; short-lived branches (under 3 days) |
| **Sorted lists** | Where a list in a shared file is unavoidable, entries are kept in alphabetical order so two additions rarely touch the same line |

## 5. Task lifecycle

```
 TODO ──► CLAIMED ──► IN PROGRESS ──► IN REVIEW ──► DONE
              │              │               │
              └──────────────┴── BLOCKED ◄───┘   (with a written reason)
```

| Step | Who | What happens |
|---|---|---|
| Ready | PM / lane lead | The task has an id, a spec reference, owned files, dependencies and a "done when" line. Its dependencies are done or have stubs. |
| Claim | Developer | Puts their name on the task in the tracker. One task per developer at a time (an AI agent session counts as one developer). |
| Branch | Developer | `git switch -c <lane>/<task-id>-<short-title>` from current `main`, for example `acc/ACC-04-reconciler` |
| Work | Developer | Follows [Spec 19](19_CODING_RULES.md). Pushes at least daily. Rebases on `main` daily. |
| Pull request | Developer | Uses the template in section 7. Links its GitHub issue with `Closes #<n>`, so that the merge closes it. |
| Review | Lane lead | Within one working day. Uses the checklist in section 8. |
| Merge | Lane lead | Squash merge. Branch deleted. |
| Blocked | Developer | Writes the reason and what is needed on the task, tells the PM, and takes another task. |

GitHub issues are the task tracker ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)): one issue per task, with its owned files and its
"done when" check, and the tracker is the master list of open work. The task board in
[Spec 23](23_TASK_BOARD.md) is the history of the first plan; it is not ticked or extended.

### 5.1 Definition of ready

A task may be started when:

- [ ] its spec section has status **Ready**,
- [ ] everything in its "Depends on" column is done **or** exists as a stub with a fake,
- [ ] its owned files are not owned by another open task,
- [ ] its "done when" line can be checked by a test.

### 5.2 Definition of done

See [Spec 19](19_CODING_RULES.md), section 16.

## 6. Contract change request

Use this when a task cannot be completed without changing something in
[Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), a JSON schema, a config field or a public name.

1. **Stop.** Do not change the contract inside a feature pull request.
2. Open an issue titled `CCR: <short description>` containing: what to change, why it is needed,
   which lanes are affected, and a proposed migration.
3. The FND lead and the leads of affected lanes agree or propose an alternative. The PM decides if
   they disagree.
4. A dedicated small pull request changes the spec, the type definitions and the fakes together.
5. The decision is recorded in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md).
6. The blocked task continues.

The Python-visible API of [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 6 and the host traits of
section 7 are part of the contract: adding a name is an ordinary pull request reviewed by the RS lead;
changing or removing one is a contract change request.

Before the M0 freeze, contract changes are ordinary pull requests by the FND lane.

## 7. Pull request template

```markdown
## Task
ACC-04 Reconciler algorithm  (spec 08, section 5)

## What changed
- ...

## Files outside my task's ownership
None.   <!-- or list each with the reason; that lane's lead must review -->

## How it was tested
- Examples E1 to E8 as unit tests
- Property test: cash never negative
- The checks of the pull request are green

## Spec
- [ ] Behaviour matches the spec, or the spec is updated in this pull request
- [ ] No contract change (or link to the CCR)

## Checklist
- [ ] Definition of done (spec 19, section 16)
- [ ] The GitHub issue is linked with `Closes #<n>`
```

## 8. Review checklist

The reviewer checks, in this order:

1. **Scope.** Only owned files changed. No unrelated edits.
2. **Contract.** Names, fields and JSON keys match Spec 03.
3. **Tests.** The test kinds required by [Spec 20](20_TESTING_AND_QUALITY.md), section 3 are present and would fail if the behaviour were wrong.
4. **Invariants.** Nothing that could break I1 to I10: look for row-order assumptions, missing per-symbol grouping, use of the decision bar's price for a fill, floats compared with `==`, naive datetimes.
5. **Rules.** [Spec 19](19_CODING_RULES.md): units in names, error messages, no hidden clock or randomness, no printing.
6. **Readability.** A new developer can follow it.

Review comments are either **must fix** or **suggestion**, and say which.

## 9. Working with AI developers

AI coding agents can take most tasks on the board. They need the same things a new human developer
needs, given explicitly.

### 9.1 What to give the agent

| Item | Content |
|---|---|
| The task card | The row from the board: id, title, owned files, dependencies, "done when" |
| The spec section | The file and section named on the card |
| Standing rules | [Spec 19](19_CODING_RULES.md) and [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md). Put a pointer to them in the repository's agent instruction file so every session loads them. |
| The boundary | "Change only these files: ... If you believe another file must change, stop and report." |
| The check | "Before a push, run the tests of what you changed (`maturin develop` first after a change to a crate) and paste the output. Finish only when every check of the pull request is green on its head ([Spec 20](20_TESTING_AND_QUALITY.md), section 9). `make logic` runs in no check: run it here when you changed a proved file." |
| The toolchain | "`cargo test` needs no Python except for `vt-py`. Run `maturin develop` after changing `vt-py` or any crate it uses, before `pytest`." |

### 9.2 Brief template

```text
You are implementing task <ID>: <title>.

Read first:
  - specs/19_CODING_RULES.md
  - specs/03_DATA_MODEL_AND_CONTRACTS.md
  - specs/<NN>_<NAME>.md, section <S>

You may change only:
  - <file 1>
  - <file 2>
  - tests/unit/<...>/test_<module>.py

Depends on (already available as code or stubs): <IDs>

Done when:
  - <done-when line from the card>
  - the acceptance items <list> of the spec are covered by tests
  - every check of the pull request is green

Rules:
  - Do not change public names, fields or JSON keys. If the spec seems wrong or incomplete,
    stop and write down the question instead of guessing.
  - Do not edit files outside the list. Do not reformat or refactor unrelated code.
  - Write the tests named in spec 20, section 3 for this kind of code.
  - Report: what you built, what you tested, anything you could not do.
```

### 9.3 Running several agents at once

| Rule | Reason |
|---|---|
| One agent, one task, one branch, one working copy (a separate git worktree or clone). | Agents sharing a working copy overwrite each other |
| Never give two running agents tasks that own the same file. | The board's "Files" column makes this checkable |
| Start agents only on tasks that meet the definition of ready. | An agent that waits for a missing dependency will invent it |
| Merge finished work in dependency order, rebasing the others. | Keeps `main` green |
| A human (or a separate review agent) reviews every pull request with the checklist in section 8. | The author should not be the only checker |

### 9.4 What to watch for in AI-written changes

- Invented names that are close to, but not the same as, Spec 03.
- Tests that restate the implementation instead of checking a hand-computed value.
- Broad `except` blocks or default values that hide an error.
- Edits outside the allowed files "to make it work".
- Golden files regenerated to make a test pass.
- Claims that tests pass without the output.

### 9.5 Tasks that should stay with a person

| Task type | Why |
|---|---|
| Verifying market facts (`PRF-08`) | Needs real sources and judgment |
| Contract freeze and contract change decisions | Affect every lane |
| Golden scenario arithmetic (`ENG-14`) | The point is an independent check |
| Milestone acceptance (`QA-04`) | Independent verification |
| Code that talks to an exchange over the network (`DAT-08`, `LIV-12`) | Endpoints, rate limits and terms of use must be checked by a person, and no order endpoint may ever appear |

### 9.5 Which kind of agent gets which task

Three tiers of AI developer are used. The tier follows the kind of work and the size on the board
([Spec 23](23_TASK_BOARD.md)), not the lane alone.

| Tier | Gets | Examples |
|---|---|---|
| **Strong** | Almost all backend work that is hard, shared or on the critical path: size `L`; **the binding and alpha host, the `Series` engine, the ledger, the account and the reconciler**; anything in a hot file; money, accounting and causality logic; network clients | `RS-02` to `RS-06`, `SER-01`, `ACC-02`, `ACC-04`, `ENG-03`, `ENG-11`, `RSK-05`, `OPT-08`, `LIV-06`, `LIV-12`, `DAT-08`, `TA-10` |
| **Medium** | Medium-size backend work with a clear spec and one owned file, and all frontend work; small, well-specified Rust modules with worked examples (for example `RSK-02`, `OPT-05`, `OPT-06`, operator modules) when a strong Rust reviewer is assigned | Operator modules (`TA-03` to `TA-09`), `PRF-01` to `PRF-03`, CLI command modules and helpers (`CLI-13`, `CLI-14`), `DAT-01`, `DAT-02`, the dataset tasks (`DAT-10` to `DAT-12`), every `WEB-*` task |
| **Light** | Simple tasks: documentation, test cases, unit tests from worked examples, checklists, configuration files, mechanical removals | `DOC-*`, `QA-05`, `PRF-04`, `SER-08`, `REG-08`, `FND-11`, `FND-12`, `FND-01`, `ACC-05`, `OPT-04` |

Rules of thumb:

- A `S` task of pure documentation or tests goes to the light tier. An `S` task that touches
  accounting, causality or contracts goes to the strong tier.
- If a medium-tier task fails review twice, move it to the strong tier and record why on the card.
- Contract tasks (`FND-09`), golden arithmetic (`ENG-14`) and verification of external facts
  (`PRF-08`, the verification part of `DAT-08` and `LIV-12`) are human-led whatever the tier.
- The tier is recorded on the task card. The reviewer is never the same agent that wrote the change.

## 10. Communication

| Need | Where |
|---|---|
| A question about a spec | An issue labelled `question` linking the spec section. The answer goes into the spec, not only into the issue. |
| A decision | Recorded in [Spec 24](24_DECISIONS_AND_OPEN_QUESTIONS.md) with a date |
| A bug | An issue with a failing test or exact reproduction steps |
| Progress | The GitHub issues and their pull requests. No separate status documents. |

Rule of thumb: if a developer had to ask, the spec was unclear. Fix the spec.

## 11. Releases

- Versioning: `0.<milestone>.<patch>` until version 1.0. M1 complete is `0.1.0`, M3 complete is `0.3.0`.
- A release is cut from `main` after milestone acceptance ([Spec 20](20_TESTING_AND_QUALITY.md), section 11).
- `CHANGELOG.md` is generated from commit messages and edited for readability.
- JSON schemas and the snapshot database schema never change incompatibly within a `0.x` series
  without a new schema version or migration.

## 12. Acceptance checklist

- [ ] `.github/CODEOWNERS` matches section 3.
- [ ] The pull request template of section 7 is in `.github/`.
- [ ] The agent instruction file at the repository root points to Specs 03, 19 and 21.
- [ ] Every task on the board names owned files, and no two tasks in the same milestone that can run in parallel own the same file.

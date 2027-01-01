# Spec 40: Strategies (several alphas combined, with versions)

| | |
|---|---|
| **Status** | **Ready; built.** The commands of section 11 exist; section 10.5 says how the assign and its gates are built and section 10.6 how a person picks Paper or Live and the symbol ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md) to [D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583). Every number in it is a default that a person can change, and none has been validated on data (section 12). |
| **Milestone** | Not on a milestone yet |
| **Owner lane** | OPT (the fit, versions and the store), LIV and CON (paper sessions and accounts), WEB (the screens of [Spec 16](16_WEB_UI.md) sections 18.36 to 18.39) |
| **Code** | `vector_trading/services/strategies/` (the fit, versions, assignments), `vector_trading/cli/commands/strategies.py`, `crates/vt-core/src/blend.rs` (the weight methods and limits), `vector_trading/services/alphas.py` (the source store), `vector_trading/services/migrations/0005_strategies.sql` |
| **Builds on** | [Spec 10](10_BACKTEST_ENGINE.md) section 7 (`combine_alphas`), [Spec 26](26_PYTHON_API_AND_VITE_UI.md) section 5.6 (library and pool), [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) sections 3.2 and 5 |
| **Related** | [Spec 10](10_BACKTEST_ENGINE.md) section 13 (books), [Spec 15](15_PAPER_TRADING.md) sections 8, 9 and 11, [Spec 33](33_LIVE_CONNECTORS.md) sections 10.1 and 14.4, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12, [Spec 06](06_CAUSALITY_AND_PARITY.md) (the prefix check) |

A strategy is several alphas traded as one. They are picked from the library, filtered for duplicates
by the correlation of their daily returns, weighted by a method fitted on past data, judged on later
data the fit never saw, and saved as a numbered version that pins everything needed to compute it
again. An account runs one version of one strategy at a time, and a single alpha is a strategy with
one member. The owner asked for this in issue #583: a flow from the alphas to a strategy (select and
filter, filter by correlation, combine and optimize, then the results as metrics and charts),
accounts that run a single alpha or a strategy, and versions of every strategy.

---

## 1. What a strategy is, and what changes

A **strategy** has a name (`^[a-z][a-z0-9_]{1,63}$`, as an alpha's) and numbered **versions**. A version
is a blend of member alphas on one dataset, one profile and one bar size, with the weights its fit
chose. It never changes once saved (section 8). `NAME@V` names a version: `crypto_core@3`.

- **Members trade as one alpha.** At every bar the version's target is the sum of its members'
  targets, each scaled to gross 1 and multiplied by its weight: the blend of `combine_alphas`
  (Spec 10 section 7). An account holds one net position per instrument (section 6).
- **A single alpha is a strategy with one member** and weight 1. It has no correlation step and no
  weights to fit, and it goes through the same versions and gates.
- **Weights change only at a refit.** A refit makes a new version (section 8.3), and no account takes
  a new version by itself (section 10).

| Exists today | Stays | Changes |
|---|---|---|
| The library (Spec 26 section 5.6): every alpha with its runs and the metrics of its newest successful one | The first step of the flow: candidates are picked from it, by hand or with its filters | Nothing; the builder reads `alphas library` |
| The pool (Spec 26 section 5.6): the correlation of daily returns on shared days, the equal-weight pool and suggestions; with `--weights`, a portfolio of the stored equity curves weighted equally, by inverse volatility or by hand | A quick in-sample look over stored runs, labelled not tradable | Nothing. A strategy's figures come from its own fit (section 5), never from the pool |
| `combine_alphas` and `backtest --combine a=0.4,b=0.6` (Spec 10 section 7) | The blend, and `--combine` for trying weights by hand | A version is this blend with weights fitted on past data and changed only by a refit, with members loaded from their pinned source (section 8.2); `backtest --strategy NAME@V` runs it |
| Walk-forward of an optimization (Spec 12 section 3.2) | Its options | A fit uses them in days and departs from it in three points (section 5.1) |
| A run keeps its alpha's `source_hash`; `alphas save` overwrites the file | The hash | A source store keeps every source by its hash (section 8.2) |
| `paper start --alpha` and `live run --alpha` (Spec 15 section 9, Spec 33 section 10.1) | Both, for a session or an account without a strategy | `--strategy NAME@V`, and the version an account is assigned (section 10) |

Weights chosen by hand stay a research tool (`--combine`): weights picked by looking at a whole period
are fitted on that period, so a version always takes its weights from a method and a walk-forward.

## 2. The flow

| Step | The person | Command | Screen ([Spec 16](16_WEB_UI.md)) |
|---|---|---|---|
| 1. Library | sees every alpha with its newest metrics | `alphas library` | S-40, step Candidates (18.37) |
| 2. Filter and select | filters the library and ticks 1 to 40 candidates; picks one dataset and one profile; each candidate must pass the prefix check ([D-03](24_DECISIONS_AND_OPEN_QUESTIONS.md)) on it | - (the page filters) | S-40, step Candidates |
| 3. Correlation check and filter | sees the correlation of every pair and which candidates the filter drops as duplicates or leaves unknown, then removes or adds candidates | `strategies fit ... --until correlation` | S-40, step Correlation |
| 4. Combine and optimize | picks the weighting method, its limits, the walk-forward and the holdout, and starts the fit as a job | `strategies fit` | S-40, step Combine |
| 5. Results | reads the out-of-sample block beside the in-sample and equal-weight ones, the charts, each member's weight, risk share and contribution, and the warnings; may look at the holdout once | `runs show`, `runs series`, `strategies holdout` | S-40, step Results |
| 6. Save as a strategy | names it: a new name is version 1, an existing one gets its next version | `strategies save` | S-40, then S-41 |

After the builder, a paper session runs the version (`paper start --strategy`), and an account takes
it once its gates pass (`strategies assign`, section 10).

## 3. Member returns and correlation

### 3.1 Member returns

The fit first runs one backtest per candidate on the fit's dataset, profile, period and settings,
with the candidate's target scaled to gross 1 at every bar (`ta.cs_scale`, as the blend scales it).
A candidate's **daily net return** is the change of the last equity of each UTC day, after fees and
slippage, on the capital of that backtest: the pool's rule (Spec 26 section 5.6). A day on which the
candidate holds nothing has a return of 0, not a gap. Its **days** start on the first day after its
warm-up (its measured lookback, [Spec 06](06_CAUSALITY_AND_PARITY.md)) and end at the fit's end. All
candidates share one dataset, so the days a pair has in common are the days of the one with fewer.

Equity curves are never correlated: two curves that both rise correlate even when their daily
returns do not.

### 3.2 Correlation

| Rule | Default | Meaning |
|---|---|---|
| Measure | Pearson on daily net returns | Spearman on the same days is the check: a pair whose Pearson and Spearman values differ by more than `unstable_gap` is listed under `rank_gap` |
| Windows | `window_days` 252, and the full history | The recent window is the last 252 shared days up to the end of the training window; the full history is every shared day up to it. A pair whose two values differ by more than `unstable_gap` (0.2) is listed as unstable |
| Minimum | `min_days` 120 | A pair with fewer shared days in the recent window has no correlation: `null`, shown as "unknown", never 0 |
| Duplicate | `threshold` 0.7, signed | A pair at 0.7 or more in the recent window is a duplicate. A strongly negative pair is not one: it hedges |

A day is a UTC day on which the dataset has a bar: 252 of them are a year of a stock market and about
eight months of a market open every day.

### 3.3 Selection in a training window

At the end of each training window (section 5.1), from returns of days in or before it:

1. A candidate with fewer than `min_days` days in the recent window is **unknown** there and gets no
   weight. It is never chosen on too little data, and a later window may select it.
2. The known candidates are ranked by the Sharpe of their daily returns in the training window, the
   highest first; a tie goes to the name that sorts first.
3. Down the ranking, a candidate is kept unless its recent correlation with a candidate already kept
   is at or above the threshold. It is then a **duplicate** of that candidate, which ranked higher on
   in-sample data.
4. A kept candidate whose returns do not move in the window (standard deviation 0) is dropped as
   `zero_volatility`.

The kept candidates are the window's members. The ranking, the correlation and the weights of a
window read only days up to its end: no later day reaches the filter.

## 4. Weights

### 4.1 Methods of version 1 and their limits

| Method | Weight of member `i` of `n` | Limits |
|---|---|---|
| `equal` (the default, and the benchmark of every fit) | `1 / n` | Ignores how much each member moves: the most volatile member carries most of the risk |
| `inverse_vol` | `1 / s_i`, scaled to sum to 1, with `s_i` the standard deviation of the member's daily returns in the training window | Ignores correlation: two members that move together are weighted as if they were independent |
| `risk_parity` | the weights at which every member adds the same share of the blend's variance (`w_i * (C w)_i` equal for every `i`), with `C` the sample covariance of the members' daily returns on the days of the training window that all of them have | Needs at least `min_days` such days and a positive definite `C`; a covariance of 252 days is noisy when there are many members. When it cannot be computed or does not converge (500 iterations, a tolerance of `1e-8` on the shares), the window falls back to `inverse_vol` and the fit warns `fallback` |

`risk_parity` starts from equal weights and runs the same steps in member order on every
machine, with no random start. The methods, the limits of 4.2 and the risk shares of section 6 are
pure functions in `crates/vt-core/src/blend.rs`, bound in `vt-py` and tested in Rust on fixed inputs.

No method of version 1 estimates expected returns: weights built on estimated returns follow the
noise of the window they are fitted on more than any other choice. Minimum variance is not in version
1 either ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

### 4.2 Limits on the weights

In this order, in each training window:

1. **Non-negative, adding up to 1.** Every method gives such weights.
2. **Cap** (`cap`, 0.20): no member above it. Weights above it are set to it and the excess is shared
   among the others in proportion to their weights, again until none is above. With `n` members the
   cap needs `n * cap >= 1`, and at `n * cap = 1` every weight is the cap, which is equal weight. A
   window that cannot meet it fails the fit with an error that names the window, its members and the
   smallest cap that works: "Fold 3 keeps 4 members (carry_demo, mom_demo, rev_demo, trend_atr); a cap
   of 0.2 needs at least 5. Add candidates or raise the cap to 0.25 or more." A one-member strategy
   has no cap.
3. **Floor** (`floor`, 0.01): a member below it is dropped from the window, and step 2 runs again.
4. **Change cap** (`max_change`, 0.10). From the previous window's traded weights `p` to this window's
   weights `t`, the traded weights are `p + k * (t - p)`, with the largest `k` from 0 to 1 at which no
   weight moves by more than `max_change`. They still add up to 1 and stay under the cap; a member
   that enters or leaves moves by the same step, so it may hold less than the floor for one window.
   The first window has no previous weights (`k = 1`); `k < 1` means the change cap bound.
5. **Leverage.** The weights split a gross of 1. The fit's `RiskConfig`
   ([Spec 09](09_RISK_AND_WEIGHT_PIPELINE.md) section 2), such as `max_gross_leverage`, applies to the
   blended target as to any alpha's.

## 5. Fitted on one period, judged on a later one

### 5.1 Walk-forward

The fit takes the options of [Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 3.2 in days: `mode`
(`rolling` or `expanding`), `window_days` (252), `step_days` (63) and `embargo_days` (0). Fold `k` fits
the selection and the weights at the end of its training window and trades them over the `step_days`
days of its test period. It departs from Spec 12 in three points ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md)):

- **The folds end where the holdout starts**, and the days left over are at the start of the data,
  not at its end. The last fold then tests the newest days before the holdout.
- **One ledger crosses the folds** (5.2). Positions carry from one fold to the next, and the trades
  between two folds' weights pay fees, as they would on an account. Spec 12 starts each fold flat.
- **Each candidate is computed once** over the whole period (3.1), not again on a panel cut at each
  fold. Every candidate passes the prefix check (D-03), so its value at a bar depends on earlier bars
  only, and its returns over the whole period are needed anyway. Spec 12 cuts the panel at each fold
  because it ranks any alpha, checked or not.

Fewer days before the holdout than `window_days + embargo_days + step_days` fail the fit with both
counts.

### 5.2 The out-of-sample ledger

The out-of-sample period runs from the first test day to the last. One backtest runs over it with the
fit's settings: at each bar the target is the blend of section 1 with the weights of the fold whose
test period holds that bar. It starts flat, with `initial_cash`. Its result is the **out-of-sample**
block, the headline of the fit.

Two more passes over the same period give the comparisons:
- **Equal weight**: the same members in each fold, each at `1 / n`, with no change cap. A fitted
  method that does not beat it out of sample adds only the risk of overfitting.
- **Without costs**: the fitted weights with fees and slippage at 0. `cost_drag` is the annual return
  of this pass minus that of the out-of-sample block.

The **in-sample** block applies each fold's weights to the members' daily returns of its own
training window (a blend of returns, without netting) and gives the mean over the folds of its
Sharpe ratio, volatility and maximum drawdown. Its other figures are `null`: a blend of returns has
no fees, turnover or round trips of its own.

### 5.3 The holdout

The last `holdout_months` (6; from 0 to 12) calendar months up to the fit's end are the **holdout**: no
fold trains or tests on them, and the fit does not compute them. `strategies holdout <fit run>`
computes them as a job and records the **look**: who, when, the dataset and the days. The holdout runs
like the walk-forward, in blocks of `step_days` days (the last block shorter), each block fitted on
the `window_days` days before it; it starts flat on its first day and carries positions across blocks.
It returns the strategy's and the equal-weight result on the holdout.

A look is meant to happen once. Each fit counts the earlier looks at a holdout of the same dataset
that overlaps its own (`holdout_looks`); a fit whose holdout was already seen warns `holdout_seen`,
because its holdout is no longer clean. A fit with `holdout_months` 0 warns `holdout_off`, except a
refit (8.3).

### 5.4 The next weights

The weights a version trades are fitted the same way on the last `window_days` days up to the fit's
end, holdout included, with the change cap against the last fold's weights. That window is `next`, and
`refit_due` is the fit's end plus `step_days` days. A version past its `refit_due` keeps trading its
weights, and the screens mark it due; only a person makes the refit (8.3).

### 5.5 Warnings

| Code | Severity | When |
|---|---|---|
| `oos_below_half` | warning | the out-of-sample Sharpe is below `oos_ratio` (0.5) times the in-sample Sharpe |
| `no_better_than_equal` | warning | the method is not `equal`, and its out-of-sample Sharpe is not above the equal-weight one |
| `short_history` | warning | the fit's data spans less than `min_years` (2) years |
| `oos_before_design` | warning | a member's source was first saved (8.2) after the out-of-sample period or the holdout began. The days before that date could be seen when the member was written, so they test the selection and the weights, not the member. Each member is listed with its count of such days |
| `unstable_weights` | warning | the change cap bound (`k < 1`) in more than `unstable_share` (0.5) of the folds |
| `risk_concentration` | warning | one member carries more than `risk_share` (0.5) of the risk of the next weights (section 6) |
| `holdout_seen` | warning | the holdout overlaps one looked at before this fit (5.3) |
| `holdout_off` | warning | `holdout_months` is 0, and the fit is not a refit |
| `holdout_below_half` | warning | on a look only: the holdout Sharpe is below `oos_ratio` times the out-of-sample Sharpe |
| `fallback` | info | `risk_parity` fell back to `inverse_vol` in the listed folds |
| `unstable_correlation` | info | a pair's recent and full correlations, or its Pearson and Spearman values, differ by more than `unstable_gap` |
| `variants` | info, always | how many fits were tried: this one and the earlier fits on the same dataset with a candidate in common. The best of many tries looks better than it is; version 1 shows the count and does not deflate the Sharpe ([Q-33](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |

Two traps have their own rule. **Look-ahead in the filter**: a window reads days up to its end only
(3.3). **Survivorship**: a deleted alpha stays in the source store, and a version records every
candidate, the dropped ones included (8.1, 8.2). vth does not build a candidate list of every alpha
that ever existed, because it has no record of when an alpha was in use (Q-33).

## 6. Netting and results per alpha

**One account, one net book.** The members' weighted targets add up per instrument into one target
(section 1). The risk pipeline, order sizing, lots, minimum order values, costs and the account's
limits then apply to that one target, as to any alpha's: a backtest, a paper session and a live run
each send one set of orders. Members hold no positions of their own, so an account never buys for one
member what it sells for another in the same bar. What netting saves shows in the residual below.

Results per member, in a fit and in paper and live:

| Figure | Definition |
|---|---|
| Weight | the member's weight in each fold and in `next`; in paper and live, the version's weight |
| Risk share | `w_i * (C w)_i / (w' C w)` on the covariance of the `next` window: the share of the blend's variance the member carries |
| Contribution | on each bar, the sum over instruments of the member's weighted target times the instrument's close-to-close return to the next bar, times the strategy's equity at the decision; added up over the period and divided by `initial_cash`. Before costs |
| Netting, costs and limits | the strategy's total return minus the sum of the contributions: fees, slippage, the fill price against the close, lots, the risk pipeline, the account's limits, and what netting saved. One line, never shared out among the members |
| Standalone | the member alone over the same out-of-sample period, from its first day in it, at gross 1 with the fit's settings |

The contributions and the residual add up to the total return. Paper sessions and live decisions
record each member's weighted target per instrument (section 9.2), so paper and live show the same
figures from their own bars.

## 7. Profiles, venues and bar sizes

- **One dataset, one profile and one bar size per strategy.** Members run on the fit's dataset, whose
  venue ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)) is the strategy's venue, under one profile.
- **Different venues or profiles: a book.** Strategies on two venues or two profiles trade together as
  a book of [Spec 10](10_BACKTEST_ENGINE.md) section 13, one leg per strategy version:
  `legs[].strategy: crypto_core@3` in place of `alpha` and `params`. The leg's dataset and profile
  must be the version's. The limits of books version 1 hold: one or two legs, daily bars, one
  currency and fixed leg weights.
- **Different bar sizes: refused in version 1.** A fit has one dataset, so its members run on one bar
  size: an alpha meant for hourly bars and one meant for daily bars cannot be members of one
  strategy, and a book refuses a leg that is not daily (Spec 10 section 13.7). Combining them needs a
  rule for what a daily decision reads of the hourly member and when, and the hourly member would
  trade up to 24 times between two daily decisions, so the result would depend on choices that
  version 1 does not make ([Q-32](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

## 8. Versions

### 8.1 What a version pins

| Pin | What |
|---|---|
| Members | each one's alpha name, `source_hash`, parameters, weight in `next` and the date its source was first saved |
| Candidates | every candidate, with its outcome in `next` (`member`, `duplicate`, `unknown`, `zero_volatility`, `below_floor`) and the number of folds that selected it |
| Method and limits | the correlation, weight, walk-forward, holdout and warning settings of the request (11.2) |
| Backtest and risk | the `BacktestConfig` and `RiskConfig` of the request with every default filled in; fees come from the profile, slippage and the fill rule from here |
| Profile | its id, its whole content and the hash of that content: a later edit of the profile file does not change the version |
| Engine | `vector_trading.__version__` and the custom operators, in the form of Spec 12 section 5.2 (`operators`) |
| Data | the dataset id, its venue and bar size, its file fingerprint at the fit (`vt1:`), its first day, `as_of` (the last bar used) and `rows_fingerprint` |
| Windows | `next`, the out-of-sample period, the holdout and `refit_due` |
| Results | the fit run, its metric blocks, its warnings and `variants` |
| Lineage | `refit_of`: the version it refits, or `null` |

`rows_fingerprint` identifies the rows the fit read, so bars appended to the file later do not change
it. It is `vt1r:` followed by the sha256 of the rows whose bar ends at or before `as_of`, ordered by
symbol and then time. Each row is the symbol in UTF-8 and a zero byte, then the time as a signed
64-bit count of nanoseconds and each number column of the panel ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md)
section 1) in schema order as a 64-bit float, all little-endian; a missing value is eight `0xFF`
bytes. The file fingerprint of [Spec 14](14_DATA_LOADING_AND_INGESTION.md) section 5 identifies a
whole file and changes with every append.

A fit whose custom operators cannot be identified (`unidentified`, Spec 12 section 5.2) can be read
but not saved: its code could not be pinned.

### 8.2 The alpha source store

Today a run keeps only its alpha's 16-hex `source_hash`, and `alphas save` overwrites the file, so no
earlier source can be read again. The store keeps each source once, by its hash, in the table
`alpha_sources` (9.2):

- **Recorded** on `alphas save` when the source imports, on `alphas new`, and on the first run of a hash
  it does not hold yet. A file that existed before the store gets its row on its first read, dated
  by the earlier of the file's modification time and its first stored run (`origin` `mtime`).
- **First saved** is when the store first held that exact source: the design date of section 5.5.
- **Never removed.** `alphas delete` removes the file, not its sources: a deleted alpha stays readable,
  and stays a candidate in the versions that list it. A source is a few kilobytes.
- **Read** with `vth alphas versions NAME` (`vt.alphas.versions.v1`: the hashes of a name, newest
  first, with their dates) and `vth alphas source NAME --hash H` (one of them).
- **Owner.** `saved_by` is who saved the source: the actor of `alphas new`, `alphas save` and `alphas
  duplicate` (`user`, `device:<id>` or `bot:<id>`), and `user` for the two routes that create and save.
  It is null for a row from before version 7, a file written by hand, an example and a source a run
  kept. The owner of an alpha is `saved_by` of the oldest row of its name, so a later save by somebody
  else does not change it. `alphas show` gives it as `owner`: `{kind, id, name}`, `kind` `agent` with the
  agent's id and name (`name` null once it is deleted) or `person` with `name` null; null when it is not
  known. A source that comes back from a worker never has one: the bundle leaves `saved_by` out and the
  main stores null.

A member runs from its pinned source through `registry.load_source`, with the import check on, never
from its file: editing or deleting the file changes no version.

### 8.3 Reproduce and refit

- **Reproduce** (`strategies reproduce NAME@V`, a job): the fit runs again from the pins: the sources
  from the store, the pinned profile content, the rows up to `as_of`, the settings, and today's
  engine. It passes when `rows_fingerprint` matches and the weights of every fold and of `next` and
  the out-of-sample metrics equal the pinned ones. When a newer engine changes a number, it fails
  with each difference listed, and the person refits on the new engine. The result is a
  `strategy_fit` run with `reproduce_of` set.
- **Refit** (`strategies fit --from-version NAME@V --end DATE`): the same candidates, sources,
  parameters, profile content and settings, with data up to `DATE` and no holdout, because the
  procedure was judged on the holdout of the version that began the line (`refit_of`, followed
  back). Saving it makes the next version of the same strategy. Its next weights are capped against
  its own last fold, as in any fit; what the move costs an account shows in the switch's trade diff
  (10.2).

No account refits or switches by itself: a person saves each version and assigns it.

## 9. Storage

### 9.1 Runs

A fit is a run of kind `strategy_fit`, and a look at a holdout a run of kind `strategy_holdout`, in the
run store ([Spec 12](12_OPTIMIZATION_AND_SNAPSHOTS.md) section 5), with `dataset`,
`dataset_fingerprint` and `profile` set and `alpha` `NULL`. A fit's `metrics` is its document (11.3);
the seven keys of the metrics line ([Spec 16](16_WEB_UI.md) section 17.5) are also copied from its
out-of-sample block to the top level of `metrics`, so `runs list` shows a fit like any run. Its series:

| Series | Rows |
|---|---|
| `equity` | the out-of-sample ledger: time, equity and drawdown (over the whole period) |
| `equal_weight` | the same columns for the equal-weight pass |
| `weights` | one row per fold and member: fold, first day, member, target and weight |
| `contributions` | one row per day: each member's cumulative contribution, and the residual |
| `members` | one row per day: each candidate's daily net return |
| `trades`, `positions` | as a backtest's |

A look stores `equity`, `equal_weight` and `weights` for the holdout. `runs delete` refuses a run that
a saved version names.

### 9.2 Tables

The tables are version 5 of the home's store, `<home>/data/vt.sqlite`, in
`vector_trading/services/migrations/0005_strategies.sql`, after the alerts table of
[Spec 30](30_MOBILE_REMOTE.md) section 14.6 (version 4); whichever card is built first takes the lower
number. The migration only adds tables, and the upgrade copies the file first, like every upgrade.

```sql
CREATE TABLE alpha_sources (
    source_hash TEXT PRIMARY KEY,          -- 16 hex, as runs.source_hash
    sha256      TEXT NOT NULL,             -- the whole digest; another source with the same 16 hex is refused
    name        TEXT NOT NULL,             -- the first alpha the source registers
    source      TEXT NOT NULL,
    first_saved TEXT NOT NULL,             -- ISO-8601 UTC
    origin      TEXT NOT NULL              -- 'save' | 'new' | 'run' | 'mtime'
    -- version 7 (0007_alpha_owner.sql) adds: saved_by TEXT, 'user' | 'device:<id>' | 'bot:<id>', or NULL (8.2)
);
CREATE INDEX alpha_sources_name ON alpha_sources(name, first_saved);

CREATE TABLE strategies (
    name    TEXT PRIMARY KEY,
    created TEXT NOT NULL
);

CREATE TABLE strategy_versions (
    strategy   TEXT NOT NULL REFERENCES strategies(name),
    version    INTEGER NOT NULL,           -- 1, 2, ... per strategy
    created    TEXT NOT NULL,
    created_by TEXT NOT NULL,              -- the client and the operating-system user: 'web:trader'
    note       TEXT NOT NULL DEFAULT '',
    fit_run    TEXT NOT NULL,
    refit_of   INTEGER,
    pins_json  TEXT NOT NULL,              -- the pins of 8.1, with the profile's content
    PRIMARY KEY (strategy, version)
);
CREATE TRIGGER strategy_versions_no_update BEFORE UPDATE ON strategy_versions
BEGIN SELECT RAISE(ABORT, 'a strategy version never changes'); END;
CREATE TRIGGER strategy_versions_no_delete BEFORE DELETE ON strategy_versions
BEGIN SELECT RAISE(ABORT, 'a strategy version is never deleted'); END;

CREATE TABLE strategy_looks (             -- each look at a holdout (5.3)
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    fit_run   TEXT NOT NULL,
    look_run  TEXT NOT NULL,
    dataset   TEXT NOT NULL,
    first_day TEXT NOT NULL,
    last_day  TEXT NOT NULL,
    by        TEXT NOT NULL,
    at        TEXT NOT NULL
);

CREATE TABLE account_assignments (        -- inserts only: the history of each account (10.2)
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    account        TEXT NOT NULL,          -- '<connector>:<account>'
    action         TEXT NOT NULL,          -- 'assign' | 'rollback' | 'unassign'
    strategy       TEXT,                   -- NULL for 'unassign'
    version        INTEGER,
    effective_from TEXT NOT NULL,          -- the first decision bar it governs (bar end, UTC)
    preview_id     TEXT NOT NULL,
    gates_json     TEXT NOT NULL,          -- every gate with its evidence at the confirm
    by             TEXT NOT NULL,
    at             TEXT NOT NULL,
    FOREIGN KEY (strategy, version) REFERENCES strategy_versions(strategy, version)
);
CREATE INDEX account_assignments_account ON account_assignments(account, seq);
-- later migrations add run_mode and symbols_json (8, 10.6) and execution_profile_json (10, 10.7)

CREATE TABLE strategy_decisions (         -- each decision of a version on an account
    account      TEXT NOT NULL,
    bar          TEXT NOT NULL,            -- the decision bar's end, UTC
    dry_run      INTEGER NOT NULL,
    strategy     TEXT NOT NULL,
    version      INTEGER NOT NULL,
    targets_json TEXT NOT NULL,            -- the net target weight of each instrument
    members_json TEXT NOT NULL,            -- each member's weighted target of each instrument
    matched      INTEGER,                  -- 1 or 0 against the version's backtest of this bar; NULL until checked
    orders       INTEGER NOT NULL,
    errors       INTEGER NOT NULL,
    at           TEXT NOT NULL,
    PRIMARY KEY (account, bar, dry_run)
);
```

The version active on an account at a decision bar is the newest row of `account_assignments` (by
`seq`) whose `effective_from` is at or before that bar; a newer row is `pending` until its bar. A
decision is checked (`matched`) once the dataset holds its bar: it matches when every instrument's
target weight is within `match_tolerance` of the version's backtest on that bar. A paper session keeps
its version in its own state file: the `sessions` table of [Spec 15](15_PAPER_TRADING.md) section 8
gains `strategy` and `version`, and a new table `member_targets` (time, member, symbol, weighted
target) keeps what `members_json` keeps for an account.

## 10. Accounts

### 10.1 One version per account

An account (`<connector>:<account>`) runs one version at a time, or none. An account with an active
version decides only with it: `live run --connector X:A` uses it, and `--alpha` on that account is
refused: "binance:main runs crypto_core@2. Unassign it first, or assign a version." An account without
one works as today, with `--alpha`. A paper session runs one version for its whole life (`paper start
--strategy NAME@V`); another version is a new session (`--new-session`), so each version's paper record
is its own. Halting an account stops its version too: the halt of [Spec 33](33_LIVE_CONNECTORS.md)
stays the one stop on every platform.

### 10.2 Pick, change and roll back

`vth strategies assign ACCOUNT NAME@V` answers a **preview** (`vt.strategies.assign.v1`, 11.5): every
gate of 10.3 with its evidence, the orders the switch would send at the latest prices with their
estimated fees and slippage, the decision bar it would take effect at, and a `preview_id`. Nothing
changes. `vth strategies assign ACCOUNT NAME@V --confirm PREVIEW_ID` records the change when every gate
passes and the preview still holds: the same versions on both sides, the same positions and the same
next decision bar. Otherwise it is refused, and the person previews again.

- **Change**: assign another version, of the same strategy or of another one.
- **Roll back**: `--rollback` in place of `NAME@V` assigns the version that was active before the
  current one.
- **Choose**: `--mode paper|live` and `--symbol S` with an assign (10.6), `--execution-profile` (10.7).
- **Unassign**: `vth strategies unassign ACCOUNT` (a preview, then `--confirm`). The account runs no
  version, and its positions stay as they are; the preview says so.
- **When**: the change takes effect at the first decision bar that closes after the confirm. At that
  bar the account decides with the new version: the orders are the difference between its positions
  and the new version's target, sized like any decision. When the account has an open order at that
  bar, the old version decides once more, the report says `switch_deferred`, and the next bar tries
  again.
- **History**: every change is a row of `account_assignments` (9.2) with who, when and the gates.
  Nothing is deleted, so every earlier version stays available to roll back to.

### 10.3 Gates: paper and sandbox before live

| Gate | Paper session | Sandbox account | Live account | Roll back |
|---|---|---|---|---|
| **Reproducible**: a passed `strategies reproduce` of the version on today's engine version | yes | yes | yes | yes |
| **Results shown**: the preview shows the out-of-sample, in-sample and equal-weight blocks and every warning, and the confirm carries its `preview_id` | printed by `paper start` before it starts | yes | yes | yes |
| **Paper stage**: a paper session of the version on a live feed (not a replay) for at least `paper_days` (14, as [Spec 15](15_PAPER_TRADING.md) section 11), every checked decision matching the version's backtest | - | yes | yes, with at least `paper_bars` (100) decided bars ([Spec 33](33_LIVE_CONNECTORS.md) section 14.4, rule 4) | - |
| **Sandbox stage**: the version active on a sandbox account of the same venue for at least `sandbox_days` (7), with at least `sandbox_fills` (10) filled orders and no decision that ended in an error | - | - | yes | - |
| **Holdout looked at**: at least one look (5.3); a second look shows `holdout_seen` | - | - | yes | - |
| **Trade diff**: the orders of the switch and their estimated cost | - | yes | yes | yes |
| **Limits**: the net book's orders pass `max_order_value`, the account's caps and the risk settings, and the account has the cash or margin for them | `--max-order-value` given | yes | yes | yes |
| **No open orders** at the confirm; the switch waits for a bar without one (10.2) | - | yes | yes | yes |
| **Approval**: who and when, recorded | the person who starts the session | `--confirm` | `--confirm` at the PC; the screen asks the person to type the account | `--confirm` |

**A refit** (8.3) inherits the paper stage, the sandbox stage and the holdout look of the version it
refits, and needs a **shadow stage** in place of a new paper stage: at least `shadow_decisions` (5)
dry-run decisions of the refit on the account (`live run --connector X:A --strategy NAME@V
--dry-run`), every one matching its backtest. A refit changes only fitted weights within pinned
rules, and a new paper stage of 100 daily bars would keep an account on weights older than the next
refit is due.

In a preview (11.5) the gates are named `reproducible`, `results_shown`, `paper_stage`,
`sandbox_stage`, `shadow_stage`, `holdout_looked_at`, `trade_diff`, `limits` and `no_open_orders`, in
this order, each only where the table asks for it; the approval is the preview's `confirmed`.

A gate that fails says what is missing: "Paper stage: 6 of 14 days and 6 of 100 decided bars (session
p_7c3e91d2)." The gate numbers can be raised in the home's settings, never lowered below these
defaults (section 12).

### 10.4 Who may do what

| Action | Terminal | Desktop and web (PC) | Tablet and phone | Bots |
|---|---|---|---|---|
| Fit, look at the holdout, save, reproduce | yes | yes | no | no |
| List, show, history | yes | yes | no; the version an account or a paper session runs shows in their rows | no: they name accounts, which no bot reads ([D-121](24_DECISIONS_AND_OPEN_QUESTIONS.md) keeps `account` out of the chat too) |
| Diff, alpha versions; a fit or a look through `runs show` and `runs series` | yes | yes | no | read only, with `platform_access: "read"` ([Spec 31](31_BOT_MODE.md) section 5.2) |
| Start a paper session of a version | yes | yes | no | no |
| Assign, roll back, unassign | yes | yes, the gateway in local mode only | no: the phone only halts ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)) | no |

### 10.5 As built

`vector_trading/services/strategies/assign.py` (the preview and the confirm), `evidence.py` (the
gates' evidence), `decide.py` (one decision of a version) and `vector_trading/services/live.py`.
The points the sections above leave to the build:

- **Gates by target.** An assign to a sandbox account asks for `reproducible`, `results_shown`,
  `paper_stage`, `trade_diff`, `limits` and `no_open_orders`; to a live account it adds
  `sandbox_stage` and `holdout_looked_at`; a refit adds `shadow_stage` and reads the paper stage,
  the sandbox stage and the holdout look along its line (`refit_of`, followed back). A roll back
  asks for `reproducible`, `results_shown`, `trade_diff`, `limits` and `no_open_orders`; an
  unassign for `trade_diff` only, which says the positions stay.
- **Evidence.** The paper stage reads the state files of the home's paper sessions (the current
  one and the ones `--new-session` set aside): a session of the version whose feed follows a
  dataset, counted in calendar days and decided bars, each decision compared with the version's
  backtest on that bar within `match_tolerance`. The sandbox stage reads the account's
  assignments, its fill journal and the decisions recorded by `live run`, on sandbox accounts
  whose connector id is the live one's plus `-sandbox` (a fake counts for itself). The shadow
  stage counts dry-run decisions recorded by `live run --strategy NAME@V --dry-run`. Gate numbers
  are read from `strategies.gates` of `<home>/data/settings.json`; a value below its default,
  or one that is not a number, is ignored.
- **The preview** reads the account's positions, cash and open orders, its instruments, and the
  touch of each symbol the switch trades when the connector has one (the bar's close
  otherwise). It writes nothing. `est_cost` is the order's value times the profile's taker fee
  plus the version's slippage. `preview_id` hashes the account, the action, the two versions,
  the positions and the decision bar, so a price tick does not stale it.
- **The confirm** builds the preview again and records the change when its `preview_id` is the
  given one and every gate passes; otherwise `STRATEGY_GATE`, and nothing is written. It sends
  no order. Every row of `account_assignments` is an insert; `rollback` assigns the version
  of the row before the newest one.
- **The switch.** `live run` resolves the version active at the decision bar. A new assignment
  is deferred (`switch_deferred`) at a bar where the account has an open order and has not yet
  decided with the new version in that mode: the old version decides once more, or nothing does
  when the account had none. Each decision of a version is a row of `strategy_decisions`.
- **`connectors accounts`** shows each account's `strategy.active` and `strategy.pending` as
  `NAME@V` or `null`; a pending unassign has no version and shows as `null`.

None of these commands joins the `mobile` scope, and none can be acted on over the live export
([Spec 38](38_LIVE_EXPORT.md)).

### 10.6 Paper or Live, and the symbol

> Built (FINAL-64, #1308): `vector_trading/services/strategies/choice.py` and
> `vector_trading/services/live_choice.py`. The rules `LIV-R25` to `LIV-R31` are in
> [Spec 43](43_LOGIC_PROOF.md) section 3.19.

**What is stored.** `account_assignments` has two more columns (migration 8), both null in every row of
before: `run_mode`, `paper` or `live`, and `symbols_json`, a sorted JSON list. A row without a mode runs
`live` and a row without symbols runs on all of them, so it decides, sends and is previewed as before, with
the same `preview_id`. A mode that vth does not know sends nothing.

**The mode.** A slot on `paper` decides on every bar and sends no order, whatever its caller asks: `live run
--live` answers `dry_run: true` with `run_mode: "paper"`, and the decision is stored with `dry_run = 1`.

| Change to | Gates |
|---|---|
| `live`, or without `--mode` | those of 10.3 |
| `paper` | `reproducible`, `results_shown`, `trade_diff` (the orders it would send) |
| `--rollback` | those of 10.3; the row before gives the mode and the symbols too. `--mode` and `--symbol` are refused |

- `--mode live`, and a roll back to a row that says `live`, are refused with `LIVE_SESSION_DEMO_ONLY` when the
  account is not proved to be a demo account ([Spec 33](33_LIVE_CONNECTORS.md) section 14.8). A real account takes
  a version without `--mode`, with every gate, as before.
- "Already runs" compares the version, the mode and the symbols, so from `paper` to `live` is a change with
  every gate.
- The mode and the symbols are part of the `preview_id`: `--confirm` needs the same ones.
- A confirm whose reads last until its decision bar closes is refused: a row is never stored for a bar that may
  be decided already.

**The symbol.** A version leaves the symbol open (`targets.mode` is `pick`, else `fixed`) when it has one
member, the `@register_alpha` of its pinned source names no `targets` and no `legs`, and its pinned dataset has
two symbols or more. The source is read and never run. `--symbol` (repeatable) is refused on a `fixed` version,
for a symbol that the dataset does not hold and for one that the account cannot trade
(`ConnectorService.instrument`), at the preview and at the confirm. A venue that does not answer keeps its own
error: ask again.

The version decides as before on its whole dataset; then every symbol that was not chosen gets the target 0, and
the weight of a chosen one stays. A holding in another symbol is sold, and the trades of the preview show it.

**A change.** Live waits for open orders (10.2). When the row before is on paper nothing decides while it waits.
A change to paper does not wait. What a running session does is in [Spec 33](33_LIVE_CONNECTORS.md) section 14.13.

**Evidence.** The time of a row on paper never counts for `sandbox_stage`. For a change with symbols only the
time whose row ran all of them counts there, and `shadow_stage` compares these symbols only. `paper_stage` counts a
session of `vth paper start`; a slot on paper does not count for it.

**The slot.** `vth live slot ACCOUNT` (`vt.live.slot.v1`) has `slot.run_mode` and `slot.picked`,
`pending.run_mode` and `pending.picked`, `choices[].targets.mode` and `.futures` (the pinned profile has the kind
`future`; no venue is asked), and `modes`: `[{mode, available, reason}]`, what the account allows. `slot.mode` keeps
its meaning, the kind of the account. On paper `slot.last_signal` is that of the newest dry run. `--choices
portfolio` gives no choice; the row of the portfolio in `sources` says why.

A fit and a look are runs (9.1), and the `runs` commands of the `mobile` scope keep them off the
tablet and the phone (owner, 2026-12-08). When a call's origin is `remote`, a paired device's call
through the gateway in remote mode or a `vth` call of a chat turn that a paired device started
(`VT_BOT_ORIGIN`, [Spec 31](31_BOT_MODE.md) section 5.3):

- `runs list` leaves out the kinds `strategy_fit` and `strategy_holdout`, also when `--kind` names
  one, and its `total` and pages count without them;
- `runs show`, `runs series`, `runs steps` and `runs compare` answer a run of either kind as they
  answer an unknown id (`STORE_ERROR`, "run '<id>' was not found").

Neither kind raises a run alert ([Spec 30](30_MOBILE_REMOTE.md) section 14.2). On any other origin a
bot reads them as the table says, and the live export, which is not the phone, lists them in its
`runs` topic ([Spec 38](38_LIVE_EXPORT.md) section 3.1). What a harness runs outside these commands
is not filtered ([Spec 31](31_BOT_MODE.md) section 4.2).

### 10.7 The execution profile of an assignment

> Built (FINAL-7615, #1408): `vector_trading/services/strategies/choice.py`, `assign.py` and `db.py`. The rules
> `EXP-R2` and `EXP-R17` are in [Spec 43](43_LOGIC_PROOF.md).

**The choice.** `strategies assign ACCOUNT NAME@V --execution-profile <id>[@<version>]|none` chooses how the orders
of the version are worked ([Spec 44](44_EXECUTION_PROFILES.md)). It is part of the assignment like the mode and the
symbols: shown in the preview and the history, given back by a roll back, and part of the `preview_id` only when it
is set, so an assignment without one keeps its id. A `--rollback` or `unassign` refuses the option.

**What is stored.** `account_assignments.execution_profile_json` (migration 10): the id, the version and the
SHA-256 that the profile had at the choice, or `{"id": "none"}`; null without a choice. A later change of the
profile changes nothing: a run takes the stored version and hash, or it is refused (Spec 44 section 12).

**Which one counts** (EXP-R2): that of the assignment in force, else that of the account. An account runs one
version and the targets of its members are netted into one order for each symbol, so a profile never belongs to a
member.

**Before the confirm.** The preview has `execution_profile`, null when no profile would count after the change and
for `unassign`:

| Field | What it holds |
|---|---|
| `id`, `version`, `hash`, `from` | the profile, and `strategy` or `account`; `hash` is null when it is not on this computer |
| `problem` | null, or `{code, message, command}`: `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_INVALID`, `EXEC_PROFILE_ALGO` or `EXEC_PROFILE_BAR`; `command` helps when one does |
| `bar` | with `EXEC_PROFILE_BAR`: `{interval, closes, trading_ends, timezone}`; else null, and null too when the market and the hours have no day in common |

`EXEC_PROFILE_BAR`: no bar of the version's dataset closes while trading time of the profile is left, by the
calendar of the market profile that the version pins. `closes` is the end of the first bar of a trading day (when
that is too late, every other one is), `trading_ends` the last close of the day less `before_close`, both in the
time zone of the hours of the execution profile. Example: the daily bar of a stock in Vietnam closes at 14:45 and
`thin-market` ends at 14:20.

With a problem `ok` is false and the exit code stays 0, so that a page can show both times. It is no gate: the
gates of 10.3 and their names do not change, and `ok` says that every gate passed and that there is no problem. The
confirm looks again and refuses with the code of the problem and the same fields in `details`, and records nothing.
`--rollback` is checked like an assign; `unassign` is never refused for a profile.

## 11. Commands and schemas

### 11.1 Commands

| Command | Schema | What |
|---|---|---|
| `strategies fit --file F` or `--request-json J` | `vt.strategies.fit.v1` | a job: the fit of 11.2, stored as a `strategy_fit` run. With `--until correlation` it stops after the members' returns and the correlation of the `next` window (step 3 of the flow) |
| `strategies fit --from-version NAME@V --end DATE` | `vt.strategies.fit.v1` | a refit (8.3) |
| `strategies holdout RUN` | `vt.strategies.holdout.v1` | a job: the holdout of a fit; records the look (5.3) |
| `strategies save RUN --name NAME [--note TEXT]` | `vt.strategies.version.v1` | saves a fit as the next version of `NAME` |
| `strategies list` | `vt.strategies.list.v1` | every strategy with its newest version and where its versions run |
| `strategies show NAME [--version V]` | `vt.strategies.show.v1` | one version (the newest by default), its stages, accounts and paper sessions, and the list of versions |
| `strategies diff NAME@A NAME@B` | `vt.strategies.diff.v1` | what differs between two versions |
| `strategies reproduce NAME@V` | `vt.strategies.fit.v1` | a job (8.3), with `reproduced` set |
| `strategies assign ACCOUNT NAME@V [--mode paper\|live] [--symbol S ...] [--execution-profile P]` or `--rollback`, `[--confirm ID]` | `vt.strategies.assign.v1` | 10.2, 10.6, 10.7 |
| `strategies unassign ACCOUNT [--confirm ID]` | `vt.strategies.assign.v1` | 10.2 |
| `strategies history ACCOUNT [--limit N]` | `vt.strategies.history.v1` | the account's changes, newest first (50 by default), each with its `run_mode`, `symbols` and `execution_profile` |
| `alphas versions NAME`; `alphas source NAME --hash H` | `vt.alphas.versions.v1`; `vt.alphas.source.v1` as today | 8.2 |
| `backtest --strategy NAME@V` | `vt.backtest.v1` | a backtest of the version on its dataset, over any `--from` and `--to` |
| `paper start --strategy NAME@V` | as today | 10.1 |
| `paper status` | as today, with the session's `strategy`, and `members` and `residual` (section 6) | [Spec 16](16_WEB_UI.md) section 18.17 |
| `connectors accounts` | as today, each row with `strategy`: the active and the pending version | [Spec 16](16_WEB_UI.md) section 18.18 |
| `live run --connector X:A [--strategy NAME@V]` | `vt.live.run.v1`, with `strategy` and `members` added | 10.1; with `--live`, `--strategy` must name the account's active version |

The text output follows [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 2: a fit prints its periods,
the three metric blocks on aligned lines, the members with weight, risk share and contribution, and
the warnings.

### 11.2 The fit request

`--file` reads YAML under the key `strategy_fit`; `--request-json` takes the same mapping, which is what
the builder sends. Every key but `dataset`, `profile` and `candidates` has the default of section 12.

```yaml
strategy_fit:
  dataset: majors_1d
  profile: binance_spot
  start: 2021-01-01
  end: 2026-11-30
  candidates:
    - {alpha: mom_demo}
    - {alpha: rev_demo}
    - {alpha: carry_demo}
    - {alpha: trend_atr, params: {atr_window: 14}}
    - {alpha: breakout_20}
    - {alpha: vol_target}
  correlation: {threshold: 0.7, window_days: 252, min_days: 120, unstable_gap: 0.2}
  weights: {method: risk_parity, cap: 0.35, floor: 0.01, max_change: 0.1}
  walk_forward: {mode: rolling, window_days: 252, step_days: 63, embargo_days: 0}
  holdout_months: 6
  backtest: {initial_cash: 10000.0, fill_at: NEXT_OPEN, slippage_bps: 5.0}
  risk: {max_gross_leverage: 1.0}
```

The example sets `cap` to 0.35: in folds 0 to 3, `vol_target` is still unknown (its warm-up is a year)
and `breakout_20` is a duplicate, so four members remain, and the default cap of 0.20 would need five.

```ts
interface Period { start: string; end: string; days: number }    // UTC dates, both included

interface StrategyFitRequest {
  dataset: string; profile: string;
  start: string | null; end: string | null;             // null: the dataset's first and last day
  candidates: { alpha: string; params: Record<string, unknown> }[];   // 1 to 40; an alpha appears once
  correlation: { threshold: number; window_days: number; min_days: number; unstable_gap: number };
  weights: { method: "equal" | "inverse_vol" | "risk_parity"; cap: number; floor: number;
             max_change: number };
  walk_forward: { mode: "rolling" | "expanding"; window_days: number; step_days: number;
                  embargo_days: number };
  holdout_months: number;
  warn: { oos_ratio: number; min_years: number; unstable_share: number; risk_share: number };
  backtest: Record<string, unknown>;    // BacktestConfig of Spec 10 section 3, without the period
  risk: Record<string, unknown>;        // RiskConfig of Spec 09 section 2
}
```

### 11.3 The fit result

```ts
interface MetricsBlock {               // the engine's definitions (Spec 10 section 5); cost_drag of 5.2
  total_return: number | null; sharpe_ratio: number | null; annual_volatility: number | null;
  max_drawdown: number | null; fee_rate: number | null; turnover: number | null;
  cost_drag: number | null; win_rate: number | null; round_trips: number | null;
}

type Outcome = "member" | "duplicate" | "unknown" | "zero_volatility" | "below_floor";

interface FitCandidate {
  alpha: string; source_hash: string; params: Record<string, unknown>;
  first_saved: string;                 // when the source store first held this source (8.2)
  first_day: string | null;            // its first day after warm-up; null if it has none in the period
  days: number;                        // its days up to the fit's end
  next: Outcome; duplicate_of: string | null;
  train_sharpe: number | null;         // its ranking value in the next window
  folds_selected: number;
}

interface FitCorrelation {             // in the next window
  alphas: string[];                    // ranked as in 3.3: the order of the matrices
  recent: (number | null)[][];         // Pearson over the last window_days shared days; null = unknown
  full: (number | null)[][];           // Pearson over every shared day up to the end
  unstable: [string, string][];        // recent and full differ by more than unstable_gap
  rank_gap: [string, string][];        // Pearson and Spearman differ by more than unstable_gap
}

interface FitFold {
  fold: number; train: Period; test: Period;
  method_used: "equal" | "inverse_vol" | "risk_parity";   // inverse_vol after a fallback
  step: number;                        // k of the change cap; 1 when it did not bind
  members: { alpha: string; target: number; weight: number }[];   // weight = traded
  dropped: { alpha: string; reason: Exclude<Outcome, "member">; of: string | null }[];
  train_sharpe: number | null;         // its weights on its own training window
  test_return: number | null;          // the ledger's return over its test period
}

interface FitWarning {
  code: string; severity: "warning" | "info"; message: string; detail: Record<string, unknown>;
}

interface StrategyFit {                // vt.strategies.fit.v1; also the metrics of a strategy_fit run
  run: string; until: "correlation" | null;
  from_version: string | null; reproduce_of: string | null;
  request: StrategyFitRequest;         // with every default filled in
  data: { dataset: string; venue: { source: string; market: string } | null; interval: string;
          profile: string; fingerprint: string; rows_fingerprint: string;
          start: string; as_of: string; days: number };
  periods: { unused: Period | null; oos: Period | null; holdout: Period | null; next: Period;
             refit_due: string };
  candidates: FitCandidate[];
  correlation: FitCorrelation;
  folds: FitFold[];                    // empty with until "correlation"
  next: { method_used: string; step: number;
          members: { alpha: string; weight: number; risk_share: number | null }[] } | null;
  metrics: { out_of_sample: MetricsBlock; in_sample: MetricsBlock;
             equal_weight: MetricsBlock } | null;
  members: { alpha: string; contribution: number | null; standalone: MetricsBlock;
             standalone_from: string | null }[];
  residual: number | null;             // netting, costs and limits (section 6)
  warnings: FitWarning[];
  variants: number; holdout_looks: number; engine_version: string;
  reproduced: { ok: boolean; differences: string[] } | null;   // with reproduce_of only
}
```

The fit of 11.2, with its folds cut to the first and the last:

```json
{"run": "r_9c1e4a7b", "until": null, "from_version": null, "reproduce_of": null,
 "request": {"dataset": "majors_1d", "profile": "binance_spot", "start": "2021-01-01", "end": "2026-11-30",
             "candidates": [{"alpha": "mom_demo", "params": {}}, {"alpha": "rev_demo", "params": {}},
                            {"alpha": "carry_demo", "params": {}}, {"alpha": "trend_atr", "params": {"atr_window": 14}},
                            {"alpha": "breakout_20", "params": {}}, {"alpha": "vol_target", "params": {}}],
             "correlation": {"threshold": 0.7, "window_days": 252, "min_days": 120, "unstable_gap": 0.2},
             "weights": {"method": "risk_parity", "cap": 0.35, "floor": 0.01, "max_change": 0.1},
             "walk_forward": {"mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0},
             "holdout_months": 6,
             "warn": {"oos_ratio": 0.5, "min_years": 2.0, "unstable_share": 0.5, "risk_share": 0.5},
             "backtest": {"initial_cash": 10000.0, "fill_at": "NEXT_OPEN", "slippage_bps": 5.0},
             "risk": {"max_gross_leverage": 1.0}},
 "data": {"dataset": "majors_1d", "venue": {"source": "binance", "market": "spot-usdt"}, "interval": "1d",
          "profile": "binance_spot",
          "fingerprint": "vt1:c5d67ce39caf1bcc3a624224e49c66adc35cee735b963208a8abf5baefaabe47",
          "rows_fingerprint": "vt1r:a81f021bb2a73e629c4edb8943578898016ca8089ef098b3e10bcfd47d70467f",
          "start": "2021-01-01", "as_of": "2026-11-30", "days": 2160},
 "periods": {"unused": {"start": "2021-01-01", "end": "2021-01-24", "days": 24},
             "oos": {"start": "2021-10-04", "end": "2026-05-31", "days": 1701},
             "holdout": {"start": "2026-06-01", "end": "2026-11-30", "days": 183},
             "next": {"start": "2026-03-24", "end": "2026-11-30", "days": 252},
             "refit_due": "2027-02-01"},
 "candidates": [
  {"alpha": "trend_atr", "source_hash": "4deee1457f2d9077", "params": {"atr_window": 14}, "first_saved": "2026-04-21T10:12:44Z",
   "first_day": "2021-03-02", "days": 2100, "next": "member", "duplicate_of": null, "train_sharpe": 1.31, "folds_selected": 27},
  {"alpha": "breakout_20", "source_hash": "59023b60a244f6c4", "params": {}, "first_saved": "2026-04-21T10:31:02Z",
   "first_day": "2021-03-02", "days": 2100, "next": "duplicate", "duplicate_of": "trend_atr", "train_sharpe": 1.18, "folds_selected": 2},
  {"alpha": "carry_demo", "source_hash": "67be89ff90514f65", "params": {}, "first_saved": "2026-03-05T14:40:19Z",
   "first_day": "2021-03-02", "days": 2100, "next": "member", "duplicate_of": null, "train_sharpe": 1.07, "folds_selected": 27},
  {"alpha": "mom_demo", "source_hash": "7171b01f192b2190", "params": {}, "first_saved": "2026-02-10T09:03:51Z",
   "first_day": "2021-03-02", "days": 2100, "next": "member", "duplicate_of": null, "train_sharpe": 0.96, "folds_selected": 27},
  {"alpha": "vol_target", "source_hash": "9bb60185a3a3b491", "params": {}, "first_saved": "2026-09-14T16:22:07Z",
   "first_day": "2022-01-01", "days": 1795, "next": "member", "duplicate_of": null, "train_sharpe": 0.83, "folds_selected": 23},
  {"alpha": "rev_demo", "source_hash": "c3869a0bb759d702", "params": {}, "first_saved": "2026-02-10T09:05:33Z",
   "first_day": "2021-03-02", "days": 2100, "next": "member", "duplicate_of": null, "train_sharpe": 0.58, "folds_selected": 27}],
 "correlation": {"alphas": ["trend_atr", "breakout_20", "carry_demo", "mom_demo", "vol_target", "rev_demo"],
  "recent": [[1.0, 0.81, 0.09, 0.46, 0.57, -0.22], [0.81, 1.0, 0.11, 0.52, 0.55, -0.25], [0.09, 0.11, 1.0, 0.12, 0.14, 0.05],
             [0.46, 0.52, 0.12, 1.0, 0.38, -0.31], [0.57, 0.55, 0.14, 0.38, 1.0, -0.08], [-0.22, -0.25, 0.05, -0.31, -0.08, 1.0]],
  "full": [[1.0, 0.78, 0.12, 0.49, 0.33, -0.19], [0.78, 1.0, 0.13, 0.55, 0.36, -0.21], [0.12, 0.13, 1.0, 0.10, 0.09, 0.02],
           [0.49, 0.55, 0.10, 1.0, 0.31, -0.27], [0.33, 0.36, 0.09, 0.31, 1.0, -0.05], [-0.19, -0.21, 0.02, -0.27, -0.05, 1.0]],
  "unstable": [["trend_atr", "vol_target"]], "rank_gap": []},
 "folds": [
  {"fold": 0, "train": {"start": "2021-01-25", "end": "2021-10-03", "days": 252},
   "test": {"start": "2021-10-04", "end": "2021-12-05", "days": 63}, "method_used": "risk_parity", "step": 1.0,
   "members": [{"alpha": "carry_demo", "target": 0.27, "weight": 0.27}, {"alpha": "mom_demo", "target": 0.22, "weight": 0.22},
               {"alpha": "rev_demo", "target": 0.31, "weight": 0.31}, {"alpha": "trend_atr", "target": 0.2, "weight": 0.2}],
   "dropped": [{"alpha": "breakout_20", "reason": "duplicate", "of": "trend_atr"}, {"alpha": "vol_target", "reason": "unknown", "of": null}],
   "train_sharpe": 1.94, "test_return": 0.031},
  {"fold": 26, "train": {"start": "2025-07-21", "end": "2026-03-29", "days": 252},
   "test": {"start": "2026-03-30", "end": "2026-05-31", "days": 63}, "method_used": "risk_parity", "step": 1.0,
   "members": [{"alpha": "carry_demo", "target": 0.23, "weight": 0.23}, {"alpha": "mom_demo", "target": 0.18, "weight": 0.18},
               {"alpha": "rev_demo", "target": 0.25, "weight": 0.25}, {"alpha": "trend_atr", "target": 0.15, "weight": 0.15},
               {"alpha": "vol_target", "target": 0.19, "weight": 0.19}],
   "dropped": [{"alpha": "breakout_20", "reason": "duplicate", "of": "trend_atr"}],
   "train_sharpe": 1.52, "test_return": 0.024}],
 "next": {"method_used": "risk_parity", "step": 1.0,
          "members": [{"alpha": "carry_demo", "weight": 0.24, "risk_share": 0.2}, {"alpha": "mom_demo", "weight": 0.17, "risk_share": 0.2},
                      {"alpha": "rev_demo", "weight": 0.26, "risk_share": 0.2}, {"alpha": "trend_atr", "weight": 0.14, "risk_share": 0.2},
                      {"alpha": "vol_target", "weight": 0.19, "risk_share": 0.2}]},
 "metrics": {
  "out_of_sample": {"total_return": 1.002, "sharpe_ratio": 1.12, "annual_volatility": 0.142, "max_drawdown": -0.163,
                    "fee_rate": 0.031, "turnover": 9.8, "cost_drag": 0.012, "win_rate": 0.53, "round_trips": 1214},
  "in_sample": {"total_return": null, "sharpe_ratio": 1.71, "annual_volatility": 0.131, "max_drawdown": -0.084,
                "fee_rate": null, "turnover": null, "cost_drag": null, "win_rate": null, "round_trips": null},
  "equal_weight": {"total_return": 0.93, "sharpe_ratio": 1.01, "annual_volatility": 0.151, "max_drawdown": -0.188,
                   "fee_rate": 0.034, "turnover": 10.6, "cost_drag": 0.013, "win_rate": 0.52, "round_trips": 1260}},
 "members": [
  {"alpha": "carry_demo", "contribution": 0.228, "standalone_from": "2021-10-04",
   "standalone": {"total_return": 0.843, "sharpe_ratio": 0.95, "annual_volatility": 0.15, "max_drawdown": -0.19,
                  "fee_rate": 0.018, "turnover": 5.1, "cost_drag": 0.007, "win_rate": 0.56, "round_trips": 233}},
  {"alpha": "mom_demo", "contribution": 0.244, "standalone_from": "2021-10-04",
   "standalone": {"total_return": 1.237, "sharpe_ratio": 0.84, "annual_volatility": 0.24, "max_drawdown": -0.31,
                  "fee_rate": 0.061, "turnover": 16.8, "cost_drag": 0.024, "win_rate": 0.51, "round_trips": 702}},
  {"alpha": "rev_demo", "contribution": 0.178, "standalone_from": "2021-10-04",
   "standalone": {"total_return": 0.577, "sharpe_ratio": 0.66, "annual_volatility": 0.17, "max_drawdown": -0.24,
                  "fee_rate": 0.074, "turnover": 21.3, "cost_drag": 0.031, "win_rate": 0.55, "round_trips": 1180}},
  {"alpha": "trend_atr", "contribution": 0.271, "standalone_from": "2021-10-04",
   "standalone": {"total_return": 1.573, "sharpe_ratio": 0.91, "annual_volatility": 0.26, "max_drawdown": -0.33,
                  "fee_rate": 0.052, "turnover": 14.2, "cost_drag": 0.021, "win_rate": 0.47, "round_trips": 612}},
  {"alpha": "vol_target", "contribution": 0.146, "standalone_from": "2022-01-01",
   "standalone": {"total_return": 0.714, "sharpe_ratio": 0.71, "annual_volatility": 0.2, "max_drawdown": -0.26,
                  "fee_rate": 0.012, "turnover": 3.9, "cost_drag": 0.005, "win_rate": 0.54, "round_trips": 141}}],
 "residual": -0.065,
 "warnings": [
  {"code": "oos_before_design", "severity": "warning",
   "message": "Every member was first saved after the out-of-sample period began, so its author could see those days: they test the selection and the weights, not the members. vol_target was also saved 105 days into the holdout.",
   "detail": {"members": {"carry_demo": {"first_saved": "2026-03-05", "oos_days": 1613, "holdout_days": 0},
                          "mom_demo": {"first_saved": "2026-02-10", "oos_days": 1590, "holdout_days": 0},
                          "rev_demo": {"first_saved": "2026-02-10", "oos_days": 1590, "holdout_days": 0},
                          "trend_atr": {"first_saved": "2026-04-21", "oos_days": 1660, "holdout_days": 0},
                          "vol_target": {"first_saved": "2026-09-14", "oos_days": 1701, "holdout_days": 105}}}},
  {"code": "unstable_correlation", "severity": "info",
   "message": "trend_atr and vol_target: 0.57 over the last 252 days, 0.33 over the full history.",
   "detail": {"unstable": [["trend_atr", "vol_target"]], "rank_gap": []}},
  {"code": "variants", "severity": "info",
   "message": "7 fits on majors_1d with a candidate in common, this one included. The best of several tries looks better than it is.",
   "detail": {"variants": 7}}],
 "variants": 7, "holdout_looks": 0, "engine_version": "0.3.1", "reproduced": null}
```

The contributions add up to 1.067 and the residual is -0.065, so together they give the total return
of 1.002. The out-of-sample Sharpe is 0.65 of the in-sample one and above the equal-weight one, so
neither `oos_below_half` nor `no_better_than_equal` is raised.

A fit with `--until correlation` has `folds` empty and `next`, `metrics` and `residual` `null`; its
`members` is empty. A failed fit is an error envelope (11.6), and a cancelled one is stored as
`cancelled` with no series, as an optimization is.

### 11.4 The holdout, the version, the list, the show, the diff and the history

```ts
interface StrategyHoldout {            // vt.strategies.holdout.v1
  run: string; fit_run: string; period: Period;
  blocks: { block: number; train: Period; test: Period;
            members: { alpha: string; weight: number }[] }[];
  metrics: { holdout: MetricsBlock; equal_weight: MetricsBlock };
  look: { number: number; by: string; at: string };   // number 1 is the first look at these days
  warnings: FitWarning[];
}

interface StrategyVersion {            // vt.strategies.version.v1
  strategy: string; version: number; created: string; created_by: string; note: string;
  fit_run: string; refit_of: number | null;
  members: { alpha: string; source_hash: string; params: Record<string, unknown>; weight: number;
             first_saved: string }[];
  candidates: { alpha: string; source_hash: string; next: Outcome; folds_selected: number }[];
  settings: Pick<StrategyFitRequest, "correlation" | "weights" | "walk_forward" | "holdout_months" | "warn">;
  backtest: Record<string, unknown>; risk: Record<string, unknown>;
  profile: { id: string; content_hash: string };   // the content is kept in the row, not shown here
  engine_version: string; operators: [string, string][];
  data: StrategyFit["data"];
  windows: { next: Period; oos: Period; holdout: Period | null; refit_due: string };
  metrics: { out_of_sample: MetricsBlock; in_sample: MetricsBlock; equal_weight: MetricsBlock };
  warnings: FitWarning[]; variants: number;
  looks: { run: string; by: string; at: string }[];
}

interface Stage {                      // evidence of 10.3, computed when read
  kind: "paper" | "sandbox" | "shadow";
  ref: string;                         // the paper session or the account
  first: string; last: string | null;  // last is null while it runs
  days: number; decisions: number; checked: number; matched: number;
  fills: number | null; errors: number | null;
  meets: ("sandbox" | "live")[];       // the targets whose gate this stage meets
  missing: string[];                   // what it still lacks, in words
}

interface StrategyShow {               // vt.strategies.show.v1
  version: StrategyVersion;
  versions: { version: number; created: string; refit_of: number | null; members: number;
              method: string; sharpe_ratio: number | null; refit_due: string }[];   // newest first
  stages: Stage[];
  accounts: { account: string; environment: "SANDBOX" | "LIVE"; version: number;
              state: "active" | "pending"; since: string }[];   // every account on any version
  paper: { session: string; version: number; since: string;
           state: "running" | "paused" | "stopped" }[];
  reproduced: { run: string; at: string; engine_version: string; ok: boolean } | null;
  due: boolean;                        // past refit_due
}

interface StrategyRow {                // an item of vt.strategies.list.v1
  name: string; created: string; versions: number;
  newest: { version: number; created: string; dataset: string; interval: string; profile: string;
            members: number; method: string; metrics: MetricsBlock;   // out of sample
            warnings: number; due: boolean };          // warnings: those of severity warning
  accounts: { account: string; environment: "SANDBOX" | "LIVE"; version: number; since: string }[];
  paper: { session: string; version: number; since: string }[];
}

interface StrategyDiff {               // vt.strategies.diff.v1
  a: string; b: string;                // NAME@V
  members: { alpha: string; a: { source_hash: string; weight: number } | null;
             b: { source_hash: string; weight: number } | null }[];
  changes: { key: string; a: unknown; b: unknown }[];   // dotted keys of settings, data and metrics
}

interface AssignmentRow {              // an item of vt.strategies.history.v1: a row of account_assignments
  action: "assign" | "rollback" | "unassign";
  strategy: string | null; version: number | null;   // null for an unassign
  effective_from: string; preview_id: string;
  gates: { gate: string; ok: boolean; detail: string }[];   // as at the confirm
  execution_profile: ChosenProfile | null;   // 10.7; null without a choice
  by: string; at: string;
}
```

`crypto_core@3`, saved from the fit of 11.3 (cut: `settings`, `backtest` and `risk` are the request's,
`data` and `metrics` the fit's):

```json
{"strategy": "crypto_core", "version": 3, "created": "2026-12-01T08:02:11Z", "created_by": "web:trader",
 "note": "risk parity, vol_target added", "fit_run": "r_9c1e4a7b", "refit_of": null,
 "members": [{"alpha": "carry_demo", "source_hash": "67be89ff90514f65", "params": {}, "weight": 0.24, "first_saved": "2026-03-05T14:40:19Z"},
             {"alpha": "mom_demo", "source_hash": "7171b01f192b2190", "params": {}, "weight": 0.17, "first_saved": "2026-02-10T09:03:51Z"},
             {"alpha": "rev_demo", "source_hash": "c3869a0bb759d702", "params": {}, "weight": 0.26, "first_saved": "2026-02-10T09:05:33Z"},
             {"alpha": "trend_atr", "source_hash": "4deee1457f2d9077", "params": {"atr_window": 14}, "weight": 0.14, "first_saved": "2026-04-21T10:12:44Z"},
             {"alpha": "vol_target", "source_hash": "9bb60185a3a3b491", "params": {}, "weight": 0.19, "first_saved": "2026-09-14T16:22:07Z"}],
 "candidates": [{"alpha": "breakout_20", "source_hash": "59023b60a244f6c4", "next": "duplicate", "folds_selected": 2},
                {"alpha": "carry_demo", "source_hash": "67be89ff90514f65", "next": "member", "folds_selected": 27},
                {"alpha": "mom_demo", "source_hash": "7171b01f192b2190", "next": "member", "folds_selected": 27},
                {"alpha": "rev_demo", "source_hash": "c3869a0bb759d702", "next": "member", "folds_selected": 27},
                {"alpha": "trend_atr", "source_hash": "4deee1457f2d9077", "next": "member", "folds_selected": 27},
                {"alpha": "vol_target", "source_hash": "9bb60185a3a3b491", "next": "member", "folds_selected": 23}],
 "profile": {"id": "binance_spot", "content_hash": "d41f860a2bc92440"},
 "engine_version": "0.3.1", "operators": [],
 "windows": {"next": {"start": "2026-03-24", "end": "2026-11-30", "days": 252},
             "oos": {"start": "2021-10-04", "end": "2026-05-31", "days": 1701},
             "holdout": {"start": "2026-06-01", "end": "2026-11-30", "days": 183}, "refit_due": "2027-02-01"},
 "variants": 7,
 "looks": [{"run": "r_2f7d0c13", "by": "web:trader", "at": "2026-12-01T08:00:40Z"}]}
```

The history of `binance:main`, `{account, items}` newest first, with the gates cut to one each:

```json
{"account": "binance:main", "items": [
 {"action": "assign", "strategy": "crypto_core", "version": 2, "effective_from": "2026-10-04T00:00:00Z",
  "preview_id": "ap_5e0b7c2f19d3a846", "by": "web:trader", "at": "2026-10-03T11:20:37Z",
  "gates": [{"gate": "shadow_stage", "ok": true, "detail": "5 of 5 dry-run decisions matched, 2026-09-29 to 2026-10-03"}]},
 {"action": "assign", "strategy": "crypto_core", "version": 1, "effective_from": "2026-09-26T00:00:00Z",
  "preview_id": "ap_c18d40e6a9b2f375", "by": "web:trader", "at": "2026-09-25T09:02:14Z",
  "gates": [{"gate": "sandbox_stage", "ok": true, "detail": "14 days and 23 fills on binance-sandbox:main, no error"}]}]}
```

The holdout of that look returned a total return of 0.039, a Sharpe of 0.71, a volatility of 0.118 and
a maximum drawdown of -0.067, against 0.022 and a Sharpe of 0.41 for equal weight, in three blocks
that end on 2026-08-02, 2026-10-04 and 2026-11-30. Its Sharpe is 0.63 of the out-of-sample one, so
`holdout_below_half` is not raised.

### 11.5 Assign

```ts
interface AssignPreview {              // vt.strategies.assign.v1
  preview_id: string;                  // "ap_" and 16 hex: a hash of what the preview shows
  account: string; environment: "SANDBOX" | "LIVE";
  action: "assign" | "rollback" | "unassign";
  from: AssignedVersion | null;
  to: AssignedVersion | null;
  effective_from: string;              // the decision bar it would take effect at
  gates: { gate: string; ok: boolean; detail: string }[];   // the gates of 10.3 for this target
  results: { metrics: StrategyVersion["metrics"]; warnings: FitWarning[] } | null;   // of the target; null to unassign
  trades: { symbol: string; side: "BUY" | "SELL"; qty: string; value: string; est_cost: string }[];
  est_cost: string; currency: string;  // the sum of est_cost
  confirmed: { by: string; at: string } | null;   // set by --confirm
  execution_profile: CountingProfile | null;   // 10.7: the profile that would count after the change
  ok: boolean;                         // every gate passed and the profile has no problem
}
interface AssignedVersion {
  strategy: string; version: number;
  run_mode: "paper" | "live" | null;   // null: not chosen, it runs live (10.6)
  symbols: string[] | null;            // null: every symbol of the version
  execution_profile?: ChosenProfile;   // only when the assignment chose one (10.7)
}
interface ChosenProfile { id: string; version?: string; sha256?: string | null }   // id "none": no version, no hash
interface CountingProfile {
  id: string; version: string | null; hash: string | null; from: "strategy" | "account";
  problem: { code: string; message: string; command: string | null } | null;
  bar: { interval: string; closes: string; trading_ends: string; timezone: string } | null;
}
```

Quantities and money are decimal strings, as in the connector documents
([Spec 33](33_LIVE_CONNECTORS.md) section 3). [Spec 16](16_WEB_UI.md) section 18.39 has the examples.

### 11.6 Errors

Three error classes, application-layer subclasses of `ConfigError` mapped in `runner.ERROR_CODES` as
the bot errors are, so the error tree of [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) does not change:

| Code | When | Example message |
|---|---|---|
| `STRATEGY_INVALID` | a request the fit refuses before computing, every problem in `problems` | "candidates[4].alpha: 'breakout_2' is not an alpha." "weights.cap: 0.2 needs at least 5 members; fold 3 keeps 4." "majors_1d has 290 days before the holdout; the walk-forward needs 315 (252 + 0 + 63)." "vol_target fails the prefix check on majors_1d (Spec 06)." |
| `STRATEGY_NOT_FOUND` | an unknown strategy, version or fit run | "Strategy 'crypto_core' has no version 4." |
| `STRATEGY_GATE` | a confirm refused: a gate fails or the preview no longer holds | "binance:main has changed since the preview (positions). Preview again." |

## 12. Defaults

Every number below is a default, not a validated finding: each can be set in the request or in the
home's settings, and the build's tests check the rules, not that these values are good.

| Setting | Default | Allowed | Section |
|---|---|---|---|
| `correlation.threshold` | 0.7 | 0.3 to 0.99 | 3.2 |
| `correlation.window_days` | 252 | 60 to 2,520 | 3.2 |
| `correlation.min_days` | 120 | 20 to `window_days` | 3.2 |
| `correlation.unstable_gap` | 0.2 | 0.05 to 1.0 | 3.2 |
| `weights.method` | `equal` | `equal`, `inverse_vol`, `risk_parity` | 4.1 |
| `weights.cap` | 0.20 | above 0 to 1.0 | 4.2 |
| `weights.floor` | 0.01 | 0 to 0.2, below `cap` | 4.2 |
| `weights.max_change` | 0.10 | above 0 to 1.0 (1.0 turns it off) | 4.2 |
| `walk_forward` | `rolling`, 252, 63, 0 | `window_days` at least `min_days`; `step_days` at least 10; `embargo_days` at least 0 | 5.1 |
| `holdout_months` | 6 | 0 to 12 | 5.3 |
| `warn` | `oos_ratio` 0.5, `min_years` 2.0, `unstable_share` 0.5, `risk_share` 0.5 | 0 to 1; `min_years` 0 to 20 | 5.5 |
| Candidates | 2 to 40, or 1 for a one-member strategy | | 2 |
| `risk_parity` | 500 iterations, `1e-8` | fixed: they are numerics, not a judgment | 4.1 |
| Gates | `paper_days` 14, `paper_bars` 100, `sandbox_days` 7, `sandbox_fills` 10, `shadow_decisions` 5, `match_tolerance` 0.001 | raised in `<home>/data/settings.json` under `strategies.gates`, never below the defaults | 10.3 |

## 13. Determinism

- No randomness: ties go to the name that sorts first, `risk_parity` starts from fixed weights, and
  members are added in name order, so the floating-point sums are the same on every run.
- The same request on the same rows, sources, profile and engine gives the same folds, weights and
  metrics: this is what `strategies reproduce` checks. `variants` and `holdout_looks` count what the
  store held when the fit ran, so they are facts of the fit, not results, and reproduce does not
  compare them.
- Times (`first_saved`, a look's `at`, an assignment's `at`) come from the injected clock; none of
  them changes a weight or a metric.

## 14. Tests

- **Rust** (`crates/vt-core/src/blend.rs`): each method on fixed returns (equal, inverse volatility, a
  covariance whose risk parity is known); the cap's sharing and its infeasible case; the floor; the
  change cap's `k`, the sum of 1 and the cap kept after it; the fallback on a covariance that is not
  positive definite; the risk shares adding up to 1.
- **Python** (`tests/python/test_strategy_fit.py`): on a small panel of fake alphas, the selection
  reads no day after its window (a member whose returns change after the training end leaves the
  window's ranking unchanged); a duplicate at 0.7 and not at -0.7; unknown below 120 days; the folds
  end at the holdout with the unused days first; one ledger carries positions across a fold boundary
  and pays its fees; the three passes; contributions plus the residual equal the total return; every
  warning on a case that raises it and a case that does not; `--until correlation`.
- **Python** (`tests/python/test_strategy_versions.py`): a save pins 8.1; the triggers refuse an
  update and a delete; reproduce passes, and fails with the difference listed after the rows before
  `as_of` change; appending bars after `as_of` keeps `rows_fingerprint`; a refit keeps the pins and
  sets `refit_of`; `alphas save` and `alphas delete` keep sources; a fit with unidentified operators
  cannot be saved; `runs delete` refuses a pinned run.
- **Python** (`tests/python/test_strategy_assign.py`, fake connectors only): each gate of 10.3 for each
  target, passing and failing, with its message; a confirm with a stale `preview_id` is refused; the
  switch takes effect at the next decision bar and is deferred by an open order; roll back; `--alpha`
  refused on an assigned account; a refit's shadow stage; the history is only inserted; a bot and the
  `mobile` scope are refused `strategies assign`, and a bot `strategies list`, `show` and `history`. Paper, Live and
  the symbol (10.6): the gates of each mode, a symbol that is fixed, not in the dataset or not tradable, a confirm with
  another choice than its preview, a roll back to a row on paper, the time that counts for the sandbox stage.
- **Logic** (`tests/logic/test_slot_choice_rules.py`): `LIV-R25` to `LIV-R31`.
- **Python** (`tests/cli/test_runs_phone.py`): with a backtest, a fit and a look stored, under the
  `remote` origin (the gateway in remote mode, and a `vth` process with `VT_BOT_ORIGIN=remote`)
  `runs list` shows and counts only the backtest, and nothing with `--kind strategy_fit`;
  `runs show`, `series`, `steps` and `compare` answer the fit and the look as unknown ids; the local
  origin lists and shows all three; a fit and a look that end raise no run alert (10.4).
- **Determinism**: a fit run twice gives identical documents and series.
- **Screens**: [Spec 16](16_WEB_UI.md) section 20 for S-39 to S-42, with the examples of sections 18.36
  to 18.39 as mock data.

## 15. Still open

- Members on different bar sizes ([Q-32](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- A deflated Sharpe and a candidate list kept from when each alpha was in use
  ([Q-33](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- Weights by hand, minimum variance and weights from expected returns stay out of version 1
  ([D-124](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
- Where the four screens sit under the three top-level items comes from the design round
  ([Spec 16](16_WEB_UI.md) section 13.1).

## 16. Acceptance checklist

- [ ] The six steps of section 2 run from the terminal and from the PC, and a saved version shows in
  `strategies list`.
- [ ] No selection, weight or warning of a fit reads a day after the end of its window (3.3, 5.1).
- [ ] The out-of-sample block is the headline of every fit, beside the in-sample and equal-weight
  blocks, and every warning of 5.5 that applies is listed.
- [ ] A look at the holdout is recorded, and a later fit of an overlapping holdout warns
  `holdout_seen`.
- [ ] A version never changes, and `strategies reproduce` rebuilds it from its pins.
- [ ] An account runs one version; a switch passes the gates of 10.3 for its target, takes effect at
  the next decision bar without open orders, and can be rolled back.
- [ ] One set of orders per bar for a version; per-member contributions and the residual add up to
  the total return.
- [ ] No fit or look reaches the tablet or the phone through `runs` or an alert (10.4).

## 17. Tasks

Built from issue #583 by the cards NEXT-05 (the blend in the Rust core), NEXT-14 (the fit and the
versions), NEXT-17 (a version in `backtest` and `paper`), NEXT-28 (assign a version to an account),
NEXT-42 (the strategy screens on the PC), NEXT-50 (switch a version through its gates), UX-08k and
UX-08l (member returns, methods, the method check and the Run slot) and BACK-B8 (the strategy leg
of a book).

## 18. The Returns view, and its combination

`strategies returns` sets the daily returns of a few alphas that trade one symbol side by side, on
the days they share ([Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 4.2). It is
research: it has no profile, nothing of it is stored, it has no version, and no account can run it.

With `--method` the candidates are also **combined** (`combined` of `vt.strategies.returns.v1`, null
without a method; `services/strategies/returns_combine.py`):

- **The weights are fitted as a fit does it**: the walk-forward of 5.1, the selection of 3.3, the
  methods of 4.1 and the limits of 4.2, over the shared days, with the `correlation` and
  `walk_forward` defaults of section 12 (252 days fitted, 63 tested, no embargo). There is no
  holdout, so the last fold ends on the last shared day. A weight never uses a day of its own test
  window. `--cap`, `--floor` and `--max-change` replace the defaults of `weights`. One candidate has
  the weight 1 and no cap.
- **The result is a mix of daily returns, not a backtest**: on each test day, the sum of each
  member's weight times its return. The weights hold for every day of a fold. Positions are not
  netted, and a change of the weights trades nothing. It is net of the fees and slippage of each
  candidate's own backtest, and of no others.
- **`metrics`** has the three blocks of a fit with the same keys: out of sample (the test days),
  equal weight (the same members at `1 / n`, with no change cap) and in sample (the mean over the
  folds of each fold's mix on its own training window, its total return too). `fee_rate`,
  `turnover`, `cost_drag`, `win_rate` and `round_trips` are null: a mix has no orders of its own.
  The risk-free rate is 0. The days per year are those of the profile stored with each run; when one
  is unknown or two differ, `sharpe_ratio` and `annual_volatility` are null and the rest stays.
- **`series`** is the test days in order: the growth of 10,000, the same at equal weight, and the
  drawdown from the running peak. **`next`** has the weights fitted on the last 252 days, for the
  days after the view.
- **A refusal** is `STRATEGY_INVALID` with a `reason`: `walk_forward` for fewer than 315 shared days
  (252 + 63), `weights` for limits out of range or that a window cannot hold.

| Field of `combined` | What |
|---|---|
| `method`, `weights` | the method asked for; `{cap, floor, max_change}` |
| `walk_forward` | `{mode, window_days, step_days, embargo_days}` |
| `folds[]` | `{fold, train, test, method_used, members, dropped}`: `train` and `test` are `{start, end, days}`, a member is `{candidate, target, weight}`, a dropped one `{candidate, reason, of}` |
| `next` | `{method_used, members}`, a member is `{candidate, weight}` |
| `metrics` | `{out_of_sample, in_sample, equal_weight}` |
| `series` | `{dates, equity, equal_weight, drawdown}` |

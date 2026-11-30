# Golden files

A golden file holds an expected output that a person has checked (Spec 20 section 6). Each set lives
in `tests/golden/<name>/` with its input, its expected output (JSON or CSV, readable in a diff) and a
`README.md` that says how the numbers were obtained.

| Set | Read by | Written by |
|---|---|---|
| `connector_valuation/` | `tests/python/test_connector_valuation_replay.py` | the `golden` fixture, on request |
| `drift_fills/` | `tests/python/test_drift_fills.py` | the `golden` fixture, on request |
| `fill_journal/` | `tests/python/test_fill_journal_replay.py` | the `golden` fixture, on request |
| `ta/` | `crates/vt-frame/tests/ta_reference.rs` | `scripts/make_ta_reference.py` (needs TA-Lib) |

## Compare

A test compares through the `golden` fixture of `tests/conftest.py`:

```python
def test_the_state(golden) -> None:
    golden.check_json("connector_valuation/day.golden.json", state)
```

The name is relative to `tests/golden/`. A run without the update request never writes: an equal
value passes, a different value fails with the diff, and a missing file fails.

## Rewrite

```bash
.venv/bin/pytest tests/python/test_connector_valuation_replay.py --update-golden
UPDATE_GOLDEN=1 .venv/bin/pytest tests/python/test_connector_valuation_replay.py
git diff tests/golden
```

Either one rewrites every golden file whose content differs, as JSON with sorted keys, two-space
indent and a final newline, and the test passes with a `GoldenRewrittenWarning` naming the file. A
file whose content is equal is left byte for byte. Only the exact value `1` turns the variable on:
unset, empty, `0` or any other value compares and never writes. CI sets neither, so in CI a mismatch
fails and nothing is written.

`cargo test` rewrites nothing: the one Rust golden test, `ta_reference.rs`, compares the operators
with values TA-Lib computed, so its files change only by rerunning `scripts/make_ta_reference.py`,
never from the Rust output. `UPDATE_GOLDEN=1` has no effect on it.

## When a rewrite is allowed

- Only when the behaviour is meant to change. The pull request says in a sentence **why** the
  expected output changed, and the diff of the golden file shows the new numbers.
- Never to make a failing test pass. A mismatch nobody intended is a bug in the code, not in the
  golden file.
- The set's `README.md` is updated in the same pull request when its numbers or their derivation
  change.

A reviewer from the ENG lane must approve a pull request that changes a golden file (Spec 20
section 6).

# pool_main

The result of `vector_trading.services.pool.build` called **without** the weight options, as main
9effd6e computed it. `tests/services/test_pool_weights.py` compares the current code with these
files, so a pool call without `weights` or `custom` keeps main's keys and values.

How the files were written (PORT-00): main's `pool.py` was taken with
`git show 9effd6e:vector_trading/services/pool.py` into a scratch module, and its `build` was run on
the test's `FakeStore(RETURNS)` with the alphas `aa, bb, cc, dd` (`output.json`, suggestions from
`ee`) and `aa, cc` with `suggest=False` (`no_suggest.json`). The JSON is written with sorted keys
and a two-space indent, as the `golden` fixture writes it. Do not rewrite them with
`--update-golden` unless the old pool call is meant to change.

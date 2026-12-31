# Execution plugin fixtures

Fixture modules for `tests/python/test_exec_plugins.py` and `tests/cli/test_exec.py`. They are
not tests and pytest does not collect them: each test puts this folder on `sys.path` and patches
`plugins._entry_points` with `importlib.metadata.EntryPoint` objects naming one module.

- `xp_good.py`: a deterministic two-slice algorithm, `xp-halves`, as an instance, a class and a
  zero-argument callable.
- `xp_steps.py`: the same algorithm of contract revision 2, with `next_step`.
- `xp_float.py`: plans a float quantity; discovery accepts it and the core models refuse it.
- `xp_bad_*.py`: modules the seam refuses with `EXEC_PLUGIN`.

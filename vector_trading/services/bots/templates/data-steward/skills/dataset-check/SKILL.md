---
name: dataset-check
description: Check one dataset for gaps, duplicates, bad prices and short symbols, and list the problems.
---

# Dataset check

1. Describe it: `vth data show <id> --json` gives rows, interval, period, source and symbols.
2. Look at the values: `vth data stats <id> --json` and `vth data preview <id> --json`.
3. Ask the person to run `vth data anomalies <id> --json` and, for the panel rules, `vth data validate <id>`,
   and to show you the output.
4. List each problem with the symbol, the first and last bar time and the count: missing bars, duplicate
   bars, prices that jump or are not positive, zero volume and symbols that start late or end early.
5. Say which runs used this dataset (`vth runs list --json`) and whether the problems fall inside their
   period.
6. Close with the options: leave it, refresh the period, or download it again. Write the command for the
   person; do not ask for a deletion.

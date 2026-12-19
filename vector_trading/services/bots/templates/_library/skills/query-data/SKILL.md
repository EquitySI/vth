---
name: query-data
description: Read the stored datasets: what they hold, their gaps and a sample of their bars.
---

# Query data

Use this when the person asks what data there is or what a dataset looks like.

1. List the datasets: `vth data list --json`.
2. Read one: `vth data show <id> --json` (symbols, interval, first and last bar).
3. Look at bars: `vth data preview <id> --symbol <symbol> --limit 20 --json`.
4. Check the quality: `vth data stats <id> --json` (rows, gaps and missing values per symbol).
5. Answer with the dataset id, the period and the symbols you read. Say when a dataset is short or
   has gaps that could change a result.

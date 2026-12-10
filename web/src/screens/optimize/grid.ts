import type { GridParam } from "../../design/contract/optimize";

// What a row of the grid searches: the values of a list, a fixed value, or an inclusive range with a step.
// The screen counts them to show "4 combinations" while the person types; the server (`optimize preview`)
// has the last word, because only it evaluates the constraint.

/** The most values one range may have: a step that is too small is an error, not a hung page. */
export const MAX_RANGE_VALUES = 10_000;

function rounded(value: number): number {
  return Math.round(value * 1e10) / 1e10;
}

/** The values of an inclusive range: 12 to 48 step 12 is 12, 24, 36, 48. */
export function rangeValues(from: number, to: number, step: number): number[] {
  if (!(step > 0) || to < from) {
    return [];
  }
  const count = Math.min(MAX_RANGE_VALUES + 1, Math.floor((to - from) / step + 1e-9) + 1);
  return Array.from({ length: count }, (_, index) => rounded(from + index * step));
}

export function valuesOfRow(row: GridParam): unknown[] {
  if (row.mode === "fixed") {
    return row.values.slice(0, 1);
  }
  if (row.mode === "list") {
    return row.values;
  }
  const [from, to, step] = row.values.map(Number);
  return rangeValues(from ?? 0, to ?? 0, step ?? 1);
}

export function countOfRow(row: GridParam): number {
  return valuesOfRow(row).length;
}

/** The product of the values of each row, before the constraint. */
export function gridProduct(grid: readonly GridParam[]): number {
  return grid.reduce((total, row) => total * countOfRow(row), 1);
}

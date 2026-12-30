import type { LibraryRow } from "../../design/contract/alphas";
import { NO_FILTERS, type BuilderModel, type Filters } from "./model";

// The alpha library of the Candidates step, filtered and sorted in the page.

const metric = (row: LibraryRow, key: string): number | null => (row.error ? null : (row.metrics?.[key] ?? null));

export function filtered(library: readonly LibraryRow[], model: Pick<BuilderModel, "filters" | "candidates">): LibraryRow[] {
  const { filters } = model;
  const words = filters.query.trim().toLowerCase();
  return library.filter((row) => {
    const sharpe = metric(row, "sharpe_ratio");
    const drawdown = metric(row, "max_drawdown");
    return (
      (words === "" || `${row.name} ${row.description} ${row.tags.join(" ")}`.toLowerCase().includes(words)) &&
      (filters.runOn === "" || row.datasets.includes(filters.runOn)) &&
      (filters.sharpe === "" || (sharpe !== null && sharpe >= Number(filters.sharpe))) &&
      (filters.drawdown === "" || (drawdown !== null && Math.abs(drawdown) * 100 <= Number(filters.drawdown))) &&
      (filters.tag === "" || row.tags.includes(filters.tag)) &&
      (!filters.ticked || model.candidates.includes(row.name))
    );
  });
}

/** The rows in the order asked for; an alpha without the figure goes last either way. */
export function sorted(rows: readonly LibraryRow[], sort: BuilderModel["sort"]): LibraryRow[] {
  const direction = sort.asc ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (sort.key === "name") {
      return direction * a.name.localeCompare(b.name);
    }
    const x = metric(a, sort.key);
    const y = metric(b, sort.key);
    if (x === null || y === null) {
      return x === y ? a.name.localeCompare(b.name) : x === null ? 1 : -1;
    }
    return direction * (x - y) || a.name.localeCompare(b.name);
  });
}

export const hasFilters = (filters: Filters) => JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);

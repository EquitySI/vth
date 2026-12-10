import type { Preview } from "../../api/types";
import type { PriceBar } from "../../design/primitives";

// One `data preview` answer read two ways: as a table of its rows and as candles of its bars. The phone never sends
// `data query` or `data bars` (Spec 30 section 4.1), so the chart is drawn from the rows the preview holds.

export type Cell = Preview["rows"][number][number];

const indexOf = (columns: readonly string[], name: string): number => columns.findIndex((column) => column.toLowerCase() === name);

const num = (cell: Cell | undefined): number | null => (typeof cell === "number" && Number.isFinite(cell) ? cell : null);

/** The time column of the preview: "datetime", or the first column. */
export function timeIndex(columns: readonly string[]): number {
  const found = indexOf(columns, "datetime");
  return found >= 0 ? found : 0;
}

/** The names of the OHLC columns the preview lacks; the chart needs all four. */
export function missingCandles(columns: readonly string[]): string[] {
  return ["open", "high", "low", "close"].filter((name) => indexOf(columns, name) < 0);
}

/** The preview's rows as candles, oldest first. A row without a readable time is left out. */
export function candlesOf(preview: Preview): PriceBar[] {
  const t = timeIndex(preview.columns);
  const at = (name: string) => indexOf(preview.columns, name);
  const [open, high, low, close, volume] = ["open", "high", "low", "close", "volume"].map(at) as [number, number, number, number, number];
  const bars = preview.rows.flatMap((row) => {
    const time = Date.parse(String(row[t] ?? ""));
    if (Number.isNaN(time)) {
      return [];
    }
    return [
      {
        t: time,
        open: num(row[open]),
        high: num(row[high]),
        low: num(row[low]),
        close: num(row[close]),
        volume: volume >= 0 ? num(row[volume]) : null,
      } satisfies PriceBar,
    ];
  });
  return bars.sort((a, b) => a.t - b.t);
}

export function formatCell(cell: Cell | undefined): string {
  if (cell === null || cell === undefined) {
    return "-";
  }
  if (typeof cell === "number") {
    return Number.isInteger(cell) ? cell.toLocaleString("en-US") : new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(cell);
  }
  return cell;
}

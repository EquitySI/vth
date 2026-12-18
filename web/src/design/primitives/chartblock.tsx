import { useState } from "react";
import css from "./chartblock.module.css";
import { MarkdownTable } from "./markdowntable";
import type { ChartSpec, Span } from "./richparse";
import { ViewBars } from "./viewbars";
import { ViewLines } from "./viewlines";
import { formatValue, type ViewFormatSpec } from "./viewformat";

// A chart in a reply (a fenced block of type `chart`): a line, bar or area chart of a few series, drawn by the view charts
// of the app, so the value shows on hover and by keyboard. "Table" swaps the drawing for the same figures as a table: the
// fallback for a reader that cannot use the chart.

const DAY_MS = 86_400_000;

const text = (value: string): Span[] => [{ kind: "text", text: value }];

function formatOf(chart: ChartSpec): ViewFormatSpec {
  return chart.format === "percent" ? { as: "percent", decimals: 1 } : { as: "number", decimals: 2 };
}

/** The rows of the table that stands for a chart: one row for each value of the axis, one column for each series. */
export function chartRows(chart: ChartSpec): { head: string[]; rows: Span[][][] } {
  const format = formatOf(chart);
  const count = Math.max(...chart.series.map((series) => series.values.length));
  const start = chart.start === null ? null : Date.parse(chart.start);
  const label = (at: number): string =>
    chart.categories[at] ?? (start === null ? String(at + 1) : new Date(start + at * chart.stepDays * DAY_MS).toISOString().slice(0, 10));
  return {
    head: [chart.type === "bar" ? "Category" : start === null ? "Point" : "Date", ...chart.series.map((series) => series.name)],
    rows: Array.from({ length: count }, (_, at) => [text(label(at)), ...chart.series.map((series) => text(formatValue(series.values[at], format)))]),
  };
}

export interface ChartBlockProps {
  chart: ChartSpec;
  /** Drawn as the table from the start (the gallery). */
  asTable?: boolean | undefined;
}

export function ChartBlock({ chart, asTable = false }: ChartBlockProps) {
  const [table, setTable] = useState(asTable);
  const format = formatOf(chart);
  const label = chart.title === "" ? `${chart.type} chart of ${chart.series.map((series) => series.name).join(", ")}` : chart.title;
  const series = chart.series.map((entry) => ({ name: entry.name, values: entry.values }));
  const start = chart.start === null ? undefined : Date.parse(chart.start);
  const count = Math.max(...chart.series.map((entry) => entry.values.length));
  const times = start === undefined ? undefined : Array.from({ length: count }, (_, at) => start + at * chart.stepDays * DAY_MS);
  const rows = chartRows(chart);
  return (
    <div className={css.block} role="group" aria-label={label}>
      <div className={css.head}>
        <strong className={css.title} dir="auto">
          {chart.title}
        </strong>
        <div className={css.switch} role="group" aria-label="Show the chart as">
          <button type="button" className={css.choice} aria-pressed={!table} onClick={() => setTable(false)}>
            Chart
          </button>
          <button type="button" className={css.choice} aria-pressed={table} onClick={() => setTable(true)}>
            Table
          </button>
        </div>
      </div>
      {table ? (
        <MarkdownTable head={rows.head} rows={rows.rows} numeric={rows.head.map((_, column) => column > 0)} cell={(spans) => spans.map((span) => span.text).join("")} label={`${label}, as a table`} />
      ) : chart.type === "bar" ? (
        <ViewBars label={label} categories={chart.categories} series={series.map((entry) => ({ name: entry.name, values: entry.values.map((value) => value ?? 0) }))} format={format} height="md" />
      ) : (
        <ViewLines label={label} times={times} series={series} format={format} area={chart.type === "area"} height="md" />
      )}
    </div>
  );
}

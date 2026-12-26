import { useMemo, useState } from "react";
import { Text as NativeText, View } from "react-native";
import { useT } from "../i18n";
import { borderWidth, radius, space } from "../tokens/tokens";
import { Segmented } from "./controls";
import { OnThePc } from "./figure";
import { MarkdownTable, cellText } from "./markdowntable";
import type { ChartSpec, Span } from "./richparse";
import { TABULAR, size as scale, useColors, weight as weights } from "./theme";

// A chart in a reply (a fenced block of type `chart`). The PC draws it; the phone says so, and shows the same figures as a
// table.

const DAY_MS = 86_400_000;
const NBSP = "\u00a0";

function valueText(value: number | null | undefined, format: ChartSpec["format"]): string {
  if (value === null || value === undefined) {
    return "-";
  }
  const digits = format === "percent" ? 1 : 2;
  const text = value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return format === "percent" ? `${text}${NBSP}%` : text;
}

const text = (value: string): Span[] => [{ kind: "text", text: value }];

/** The table that stands for a chart: one row for each value of the axis, one column for each series. */
export function chartRows(chart: ChartSpec): { head: string[]; rows: Span[][][] } {
  const count = Math.max(...chart.series.map((series) => series.values.length));
  const start = chart.start === null ? null : Date.parse(chart.start);
  const day = (at: number): string => {
    const date = new Date((start ?? 0) + at * chart.stepDays * DAY_MS);
    return Number.isNaN(date.getTime()) ? String(at + 1) : date.toISOString().slice(0, 10);
  };
  return {
    head: [chart.type === "bar" ? "Category" : start === null ? "Point" : "Date", ...chart.series.map((series) => series.name)],
    rows: Array.from({ length: count }, (_, at) => [
      text(chart.categories[at] ?? (start === null ? String(at + 1) : day(at))),
      ...chart.series.map((series) => text(valueText(series.values[at], chart.format))),
    ]),
  };
}

export interface ChartBlockProps {
  chart: ChartSpec;
  /** Drawn as the table from the start. */
  asTable?: boolean | undefined;
}

export function ChartBlock({ chart, asTable = false }: ChartBlockProps) {
  const colors = useColors();
  const t = useT();
  const [table, setTable] = useState(asTable);
  const { head, rows } = useMemo(() => chartRows(chart), [chart]);
  const names = chart.series.map((series) => series.name).join(", ");
  const label = chart.title === "" ? `Chart of ${names}` : `Chart: ${chart.title}`;
  return (
    <View accessibilityLabel={label} style={{ backgroundColor: colors.bg.surface, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, gap: space[2], minWidth: 0, padding: space[3] }}>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[3], justifyContent: "space-between" }}>
        <NativeText translate="no" numberOfLines={2} style={{ color: colors.text.default, flex: 1, fontSize: scale.sm, fontWeight: weights.medium }}>
          {chart.title}
        </NativeText>
        <Segmented
          size="sm"
          label="Show the chart as"
          value={table ? "table" : "chart"}
          options={[
            { value: "chart", label: "Chart" },
            { value: "table", label: "Table" },
          ]}
          onChange={(value) => setTable(value === "table")}
        />
      </View>
      {table ? (
        <MarkdownTable
          // The first head is a word of the app; the others are the names of the series.
          head={head.map((name, column) => (column === 0 ? t(name) : name))}
          rows={rows}
          numeric={head.map((_, column) => column > 0)}
          cell={(spans) => <NativeText translate="no" style={{ color: colors.text.default, fontSize: scale.sm, ...TABULAR }}>{cellText(spans)}</NativeText>}
        />
      ) : (
        <OnThePc icon="chart" about={names} />
      )}
    </View>
  );
}

import { useMemo, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon } from "./icons";
import type { Span } from "./richparse";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

// A table in a reply: compact, with a sideways scroll inside its own box. A table of more than 8 rows shows the first 8
// and "Show all 40 rows"; opened, it keeps its head while it scrolls in a box of its own. A very long one opens in steps,
// for the phone draws every row it shows. A head sorts its column: ascending, descending, as written.

export const COLLAPSED_ROWS = 8;
/** How many rows "Show all" opens at once. */
const STEP_ROWS = 200;
/** 22 rem of the design. */
const TALL = 352;

type Direction = "ascending" | "descending";

/** What a cell says in plain words. */
export function cellText(spans: readonly Span[]): string {
  return spans.map((span) => span.text).join("");
}

/** The figure in a cell: "+12.4 %" is 12.4 and "1,200" is 1200. Null when it holds none. */
export function figureOf(text: string): number | null {
  const found = /[+\-\u2212]?\d[\d,]*\.?\d*/.exec(text);
  const value = found ? Number(found[0].replaceAll(",", "").replace("\u2212", "-")) : Number.NaN;
  return Number.isFinite(value) ? value : null;
}

/** The rows in the order a head asks for; equal rows keep the order they were written in, one without a figure goes last. */
export function sortRows<T>(rows: readonly T[], text: (row: T) => string, numeric: boolean, direction: Direction): T[] {
  const sign = direction === "ascending" ? 1 : -1;
  const keyed = rows.map((row) => ({ row, words: text(row), figure: numeric ? figureOf(text(row)) : null }));
  keyed.sort((a, b) => {
    if (!numeric) {
      return a.words.localeCompare(b.words, "en", { numeric: true }) * sign;
    }
    if (a.figure === null || b.figure === null) {
      return Number(a.figure === null) - Number(b.figure === null);
    }
    return (a.figure - b.figure) * sign;
  });
  return keyed.map((entry) => entry.row);
}

/** How wide a column is: by its longest words, between a thumb and about half a phone. */
function widthOf(longest: number): number {
  return Math.min(220, Math.max(64, Math.round(longest * scale.sm * 0.62) + space[4] * 2 + 18));
}

export interface MarkdownTableProps {
  head: readonly string[];
  rows: readonly (readonly (readonly Span[])[])[];
  numeric: readonly boolean[];
  /** Draws what a cell holds (text, code, a link to a page). */
  cell: (spans: readonly Span[]) => ReactNode;
  /** The table's name for a screen reader, when it has one. */
  label?: string | undefined;
  /** Drawn with its rows opened from the start. */
  expanded?: boolean | undefined;
}

export function MarkdownTable({ head, rows, numeric, cell, label, expanded = false }: MarkdownTableProps) {
  const colors = useColors();
  const [limit, setLimit] = useState(expanded ? STEP_ROWS : COLLAPSED_ROWS);
  const [sort, setSort] = useState<{ column: number; direction: Direction } | null>(null);
  const ordered = useMemo(
    () => (sort ? sortRows(rows, (row) => cellText(row[sort.column] ?? []), numeric[sort.column] === true, sort.direction) : rows),
    [rows, sort, numeric],
  );
  const long = rows.length > COLLAPSED_ROWS;
  const open = long && limit > COLLAPSED_ROWS;
  const shown = ordered.slice(0, limit);
  const widths = useMemo(
    () => head.map((title, column) => widthOf(rows.slice(0, STEP_ROWS).reduce((most, row) => Math.max(most, cellText(row[column] ?? []).length), title.length))),
    [head, rows],
  );
  const press = (column: number) => {
    setSort(sort?.column !== column ? { column, direction: "ascending" } : sort.direction === "ascending" ? { column, direction: "descending" } : null);
  };
  const line = { borderColor: colors.border.default, flexDirection: "row" } as const;
  const body = shown.map((row, at) => (
    <View key={at} testID="table-row" style={{ ...line, borderTopWidth: borderWidth.thin }}>
      {head.map((_, column) => (
        <View key={column} style={{ alignItems: numeric[column] ? "flex-end" : "flex-start", justifyContent: "center", minHeight: target.row, paddingHorizontal: space[4], paddingVertical: space[1], width: widths[column] }}>
          {cell(row[column] ?? [])}
        </View>
      ))}
    </View>
  ));
  const next = Math.min(STEP_ROWS, rows.length - limit);
  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <ScrollView
        horizontal
        nestedScrollEnabled
        accessibilityLabel={label ?? `Table: ${head.join(", ")}`}
        style={{ borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, flexGrow: 0 }}
      >
        <View>
          <View style={{ ...line, backgroundColor: colors.bg.raised }}>
            {head.map((title, column) => {
              const direction = sort?.column === column ? sort.direction : null;
              return (
                <Pressable
                  key={column}
                  accessibilityRole="button"
                  accessibilityHint={direction === "ascending" ? "Sorted ascending" : direction === "descending" ? "Sorted descending" : "Sorts by this column"}
                  onPress={() => press(column)}
                  style={{ alignItems: "center", flexDirection: numeric[column] ? "row-reverse" : "row", gap: space[1], minHeight: target.touch, paddingHorizontal: space[4], width: widths[column] }}
                >
                  <NativeText translate="no" style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm, fontWeight: weights.medium }}>
                    {title}
                  </NativeText>
                  {direction ? (
                    <InkContext.Provider value={colors.text.muted}>
                      <Icon name={direction === "descending" ? "arrowDown" : "arrowUp"} size={14} />
                    </InkContext.Provider>
                  ) : null}
                </Pressable>
              );
            })}
          </View>
          {open ? (
            <ScrollView nestedScrollEnabled style={{ maxHeight: TALL }}>
              {body}
            </ScrollView>
          ) : (
            body
          )}
        </View>
      </ScrollView>
      {long ? (
        <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[3], justifyContent: "space-between" }}>
          <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.muted, fontSize: scale.sm }}>
            {limit >= rows.length ? `All ${rows.length} rows` : `First ${limit} of ${rows.length} rows`}
          </NativeText>
          <View style={{ flexDirection: "row", gap: space[3] }}>
            {next > 0 ? (
              <Button
                variant="link"
                size="sm"
                label={rows.length <= STEP_ROWS ? `Show all ${rows.length} rows` : `Show ${open ? next : STEP_ROWS} ${open ? "more" : "rows"}`}
                onPress={() => setLimit(open ? limit + STEP_ROWS : STEP_ROWS)}
              />
            ) : null}
            {open ? <Button variant="link" size="sm" label={`Show first ${COLLAPSED_ROWS} rows`} onPress={() => setLimit(COLLAPSED_ROWS)} /> : null}
          </View>
        </View>
      ) : null}
    </View>
  );
}

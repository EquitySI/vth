import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { TABULAR, size as scale, useColors, weight as weights } from "./theme";

export interface DataGridColumn {
  key: string;
  header: string;
  /** Numbers sit at the end. */
  align?: "start" | "end" | undefined;
}

export interface DataGridProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: readonly DataGridColumn[];
  /** The cells as text, formatted by the screen. A row is as long as `columns`. */
  rows: readonly (readonly string[])[];
  /** The column the rows are sorted by. */
  sort?: { key: string; asc: boolean } | null | undefined;
  /** Sort by a column; without it no header is a button. */
  onSort?: ((key: string) => void) | undefined;
  /** Show this many rows and scroll the rest inside the grid, with the header kept in view. */
  visibleRows?: number | undefined;
}

const CELL = 120;

/** The rows of a dataset or of a query: dense, sortable, scrolling inside itself on every width. */
export function DataGrid({ label, columns, rows, sort, onSort, visibleRows }: DataGridProps) {
  const colors = useColors();
  const cell = (align: DataGridColumn["align"]) => ({ alignItems: align === "end" ? "flex-end" : "flex-start", justifyContent: "center", minHeight: target.row, paddingHorizontal: space[2], width: CELL }) as const;
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ borderColor: colors.border.default, borderWidth: borderWidth.thin, minWidth: 0 }}>
      <ScrollView horizontal showsHorizontalScrollIndicator>
        <View>
          <View style={{ backgroundColor: colors.bg.raised, flexDirection: "row" }}>
            {columns.map((column) => {
              const on = sort?.key === column.key;
              return (
                <Pressable
                  key={column.key}
                  accessibilityRole={onSort ? "button" : "header"}
                  aria-sort={on ? (sort?.asc ? "ascending" : "descending") : undefined}
                  disabled={!onSort}
                  onPress={() => onSort?.(column.key)}
                  style={{ ...cell(column.align), flexDirection: "row", gap: space[1], minHeight: onSort ? target.touch : target.row }}
                >
                  <NativeText style={{ color: colors.text.default, fontSize: scale.sm, fontWeight: weights.bold }}>{column.header}</NativeText>
                  {on ? <Icon name={sort?.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                </Pressable>
              );
            })}
          </View>
          <ScrollView nestedScrollEnabled style={{ maxHeight: visibleRows ? target.row * visibleRows : undefined }}>
            {rows.map((cells, index) => (
              <View key={`${index}:${cells[0] ?? ""}`} style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row" }}>
                {cells.map((text, at) => (
                  <View key={columns[at]?.key ?? at} style={cell(columns[at]?.align)}>
                    <NativeText numberOfLines={1} style={{ color: colors.text.default, fontSize: scale.sm, ...TABULAR }}>
                      {text}
                    </NativeText>
                  </View>
                ))}
              </View>
            ))}
          </ScrollView>
        </View>
      </ScrollView>
    </View>
  );
}

import { ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, space, target } from "../tokens/tokens";
import { TABULAR, size as scale, useColors, weight as weights } from "./theme";

export interface ScrollTableProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  head: readonly string[];
  /** The cells as text, formatted by the screen. A row is as long as `head`. */
  rows: readonly (readonly string[])[];
  /** Per column: numbers sit at the end. Missing entries start. */
  align?: readonly ("start" | "end")[] | undefined;
  /** Keep the first column in view while the others scroll: the symbol of a row of numbers. */
  stickyFirst?: boolean | undefined;
  /** Show this many rows and scroll the rest inside the table, with the header kept in view. */
  visibleRows?: number | undefined;
}

const CELL = 96;

/** A table of figures that keeps its columns and scrolls sideways inside itself, on every width: a data
 * preview, a statistics table. Unlike Table it never turns its rows into cards. */
export function ScrollTable({ label, head, rows, align = [], stickyFirst = false, visibleRows }: ScrollTableProps) {
  const colors = useColors();
  const cell = (column: number) =>
    ({
      alignItems: align[column] === "end" ? "flex-end" : "flex-start",
      backgroundColor: stickyFirst && column === 0 ? colors.bg.surface : undefined,
      justifyContent: "center",
      minHeight: target.row,
      paddingHorizontal: space[2],
      width: CELL,
    }) as const;
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ borderColor: colors.border.default, borderWidth: borderWidth.thin, minWidth: 0 }}>
      <ScrollView horizontal>
        <View>
          <View style={{ backgroundColor: colors.bg.raised, flexDirection: "row" }}>
            {head.map((title, column) => (
              <View key={title} style={cell(column)}>
                <NativeText numberOfLines={1} style={{ color: colors.text.default, fontSize: scale.sm, fontWeight: weights.bold }}>{title}</NativeText>
              </View>
            ))}
          </View>
          <ScrollView nestedScrollEnabled style={{ maxHeight: visibleRows ? target.row * visibleRows : undefined }}>
            {rows.map((cells, index) => (
              <View key={`${index}:${cells[0] ?? ""}`} style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row" }}>
                {cells.map((text, column) => (
                  <View key={head[column] ?? column} style={cell(column)}>
                    <NativeText numberOfLines={1} style={{ color: colors.text.default, fontSize: scale.sm, ...TABULAR }}>{text}</NativeText>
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

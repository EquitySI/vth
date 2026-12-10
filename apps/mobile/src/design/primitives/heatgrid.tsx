import { useState } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { useT } from "../i18n";
import { borderWidth, space, target } from "../tokens/tokens";
import type { GridCell } from "./scrub";
import { TABULAR, mixColors, size as scale, useColors, weight as weights } from "./theme";

export interface HeatGridProps {
  /** The grid's name for screen readers: "Correlation of the pool". */
  label: string;
  /** The series, in the order of the rows and of the columns. */
  names: readonly string[];
  /** values[row][column], from -1 to 1; null where the series does not vary. */
  values: readonly (readonly (number | null)[])[];
  /** The text of a cell: "0.42". */
  format: (value: number) => string;
  /** Show this many rows and scroll the rest inside the grid. */
  visibleRows?: number | undefined;
  /** The cell read out before anyone points at the grid. */
  defaultCell?: GridCell | undefined;
  /** What an empty cell says, and why, when "n/a, one of them does not vary" is not the reason. */
  missing?: { text: string; reason: (row: number, column: number) => string } | undefined;
  /** A pair to look at: its note marks the cell (a sign and a dashed frame) and is read out with it. */
  flag?: ((row: number, column: number) => string | undefined) | undefined;
  /** Narrower cells, for a grid of many series. */
  compact?: boolean | undefined;
}

/** The strongest tint, in percent of the colour mixed into the surface: text stays readable on it. */
const STRONGEST = 42;

/** A grid of figures tinted by their strength: a press on a cell reads its pair under the grid. */
export function HeatGrid({ label, names, values, format, visibleRows, defaultCell, missing, flag, compact }: HeatGridProps) {
  const colors = useColors();
  const t = useT();
  const [picked, setPicked] = useState<GridCell | null>(defaultCell ?? null);
  const cell = picked && picked.row < names.length && picked.column < names.length ? picked : null;
  const side = compact ? 44 : 56;
  const textOf = (row: number, column: number) => {
    const value = values[row]?.[column] ?? null;
    return value === null ? (missing?.text ?? "n/a") : format(value);
  };
  const reading = (at: GridCell) => {
    const pair = at.row === at.column ? t("{} with itself", names[at.row] ?? "") : t("{} and {}", names[at.row] ?? "", names[at.column] ?? "");
    const value = values[at.row]?.[at.column] ?? null;
    const none = missing ? `${t(missing.text)}, ${t(missing.reason(at.row, at.column))}` : t("no value, one of them does not vary");
    const note = flag?.(at.row, at.column);
    return `${pair}: ${value === null ? none : format(value)}${note ? `. ${t(note)}` : ""}`;
  };
  return (
    <View style={{ gap: space[2], minWidth: 0 }}>
      <View accessibilityRole="list" accessibilityLabel={label} style={{ borderColor: colors.border.default, borderWidth: borderWidth.thin }}>
        <ScrollView nestedScrollEnabled style={{ maxHeight: visibleRows ? (target.row + 2) * (visibleRows + 1) : undefined }}>
          <ScrollView horizontal>
            <View>
              <View style={{ flexDirection: "row" }}>
                <View style={{ width: 120 }} />
                {names.map((name, column) => (
                  <View key={`${column}:${name}`} style={{ alignItems: "center", width: side }}>
                    <NativeText style={{ color: cell?.column === column ? colors.text.default : colors.text.muted, fontSize: scale.xs, fontWeight: weights.bold }}>{column + 1}</NativeText>
                  </View>
                ))}
              </View>
              {names.map((name, row) => (
                <View key={`${row}:${name}`} style={{ flexDirection: "row" }}>
                  <View accessibilityLabel={name} style={{ flexDirection: "row", gap: space[1], justifyContent: "flex-start", paddingRight: space[2], width: 120 }}>
                    <NativeText style={{ color: colors.text.muted, fontSize: scale.xs, minWidth: 14 }}>{row + 1}</NativeText>
                    <NativeText numberOfLines={1} style={{ color: cell?.row === row ? colors.text.default : colors.text.muted, flex: 1, fontSize: scale.xs }}>{name}</NativeText>
                  </View>
                  {names.map((other, column) => {
                    const value = values[row]?.[column] ?? null;
                    const self = row === column;
                    const strength = value === null ? 0 : Math.min(1, Math.abs(value)) * STRONGEST;
                    const fill = self || value === null || Math.abs(value) <= 0.005 ? colors.bg.surface : mixColors(value > 0 ? colors.status.infoFill : colors.status.warningFill, colors.bg.surface, strength);
                    const flagged = flag?.(row, column) !== undefined;
                    const on = cell?.row === row && cell.column === column;
                    return (
                      <Pressable
                        key={`${column}:${other}`}
                        accessibilityRole="button"
                        accessibilityLabel={reading({ row, column })}
                        onPress={() => setPicked({ row, column })}
                        style={{ alignItems: "center", backgroundColor: fill, borderColor: on ? colors.border.focus : flagged ? colors.status.warning : "transparent", borderStyle: flagged && !on ? "dashed" : "solid", borderWidth: on || flagged ? borderWidth.focus : 0, height: target.row + 2, justifyContent: "center", width: side }}
                      >
                        <NativeText style={{ color: colors.text.default, fontSize: scale.xs, ...TABULAR }}>
                          {textOf(row, column)}
                          {flagged ? " ≠" : ""}
                        </NativeText>
                      </Pressable>
                    );
                  })}
                </View>
              ))}
            </View>
          </ScrollView>
        </ScrollView>
      </View>
      <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.muted, fontSize: scale.sm }}>
        {cell ? reading(cell) : "Point at a cell, or use the arrow keys, to read a pair."}
      </NativeText>
    </View>
  );
}

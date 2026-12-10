import { Text as NativeText, View } from "react-native";
import { borderWidth, space } from "../tokens/tokens";
import { HintButton } from "./hint";
import { TABULAR, size as scale, toneColor, useColors, weight as weights } from "./theme";
import type { Tone } from "./text";

// Several blocks of the same figures side by side, one figure a row, so each is read across: the result of a fit
// beside what it is compared with. One column can be marked as the result, in a word and a tint.

export interface BlockColumn {
  title: string;
  /** Under the title: what the block is. */
  note?: string | undefined;
  /** The word that marks this block ("Result"); its column is tinted. */
  mark?: string | undefined;
}

export interface BlockRow {
  label: string;
  /** One value per column. Two figures that belong together are written with a slash. */
  values: readonly (string | readonly string[])[];
  tones?: readonly (Tone | undefined)[] | undefined;
  /** What the figure means: asked of its name by a long press. */
  hint?: string | undefined;
}

export interface BlockTableProps {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: readonly BlockColumn[];
  rows: readonly BlockRow[];
}

export function BlockTable({ label, columns, rows }: BlockTableProps) {
  const colors = useColors();
  const cell = (marked: boolean) => ({ backgroundColor: marked ? colors.bg.highlight : "transparent", flex: 1, justifyContent: "center", minWidth: 0, padding: space[2] }) as const;
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ minWidth: 0 }}>
      <View style={{ flexDirection: "row" }}>
        <View style={{ flex: 1.2 }} />
        {columns.map((column) => (
          <View key={column.title} style={{ ...cell(Boolean(column.mark)), alignItems: "flex-end" }}>
            <NativeText style={{ color: colors.text.default, fontSize: scale.sm, fontWeight: weights.bold }}>{column.title}</NativeText>
            {column.mark ? <NativeText style={{ color: colors.status.info, fontSize: scale.xs, fontWeight: weights.bold }}>{column.mark}</NativeText> : null}
            {column.note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{column.note}</NativeText> : null}
          </View>
        ))}
      </View>
      {rows.map((row) => (
        <View key={row.label} style={{ alignItems: "stretch", borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row" }}>
          <View style={{ flex: 1.2, justifyContent: "center", paddingVertical: space[1] }}>
            {row.hint ? (
              <HintButton lines={[row.hint]}>{row.label}</HintButton>
            ) : (
              <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{row.label}</NativeText>
            )}
          </View>
          {row.values.map((value, index) => (
            <View key={columns[index]?.title ?? index} style={{ ...cell(Boolean(columns[index]?.mark)), alignItems: "flex-end" }}>
              <NativeText style={{ color: toneColor(colors, row.tones?.[index]), fontSize: scale.md, ...TABULAR }}>
                {typeof value === "string" ? value : value.map((part, at) => `${at > 0 ? " / " : ""}${part}`).join("")}
              </NativeText>
            </View>
          ))}
        </View>
      ))}
    </View>
  );
}

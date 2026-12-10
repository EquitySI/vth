import type { ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { app, borderWidth, space, target } from "../tokens/tokens";
import { Checkbox } from "./controls";
import { HintButton } from "./hint";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export interface DenseColumn<T> {
  key: string;
  header: string;
  /** What a short header means, read after it: "Lev." and then "max leverage". */
  means?: string | undefined;
  /** What the column's figure is: asked of its header by a long press. */
  hint?: string | undefined;
  cell: (row: T) => ReactNode;
  align?: "start" | "end" | undefined;
  sortable?: boolean | undefined;
  /** Left out on a narrow container: 1 goes first (below 760 px), then 2 (below 620 px). The row's own view
   * still shows it. */
  drop?: 1 | 2 | undefined;
  /** The column's share of the table's width, in percent: tables stacked one under another line up. */
  share?: number | undefined;
  /** The name of the row: its row header, and the button when the table opens rows. */
  primary?: boolean | undefined;
  /** One line cut with an ellipsis, taking the room that is left. */
  clip?: boolean | undefined;
  /** The whole text of a clipped cell, shown on a long press. */
  full?: ((row: T) => string) | undefined;
  /** The cell holds a control of its own: it stays above the row's target. */
  control?: boolean | undefined;
}

export interface DenseTableProps<T> {
  /** The table's name: screen readers announce it, and nothing draws it. */
  label: string;
  columns: DenseColumn<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  onOpen?: ((row: T) => void) | undefined;
  /** Read after the row's name: "Open profile binance_spot". */
  openLabel?: ((row: T) => string) | undefined;
  /** The row whose details are shown beside the table. */
  current?: string | null | undefined;
  /** The row that is open under itself: `onOpen` toggles it. */
  expanded?: { key: string | null; detail: (row: T) => ReactNode } | undefined;
  picks?:
    | {
        picked: readonly string[];
        limit: number;
        onToggle: (key: string) => void;
        label: (row: T) => string;
        disabled?: ((row: T) => boolean) | undefined;
        /** No tick can change: what they feed is running. */
        locked?: boolean | undefined;
      }
    | undefined;
  sort?: { key: string | null; asc: boolean; onSort: (key: string) => void } | undefined;
}

function Cell({ children }: { children: ReactNode }) {
  const colors = useColors();
  return typeof children === "string" || typeof children === "number" ? (
    <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{children}</NativeText>
  ) : (
    <>{children}</>
  );
}

/** Rows of figures: on the phone and the tablet each row is a card with the name of the row as its title. */
export function DenseTable<T>(props: DenseTableProps<T>) {
  const { label, columns, rows, rowKey, onOpen, current, expanded, picks, sort } = props;
  const colors = useColors();
  const primary = columns.find((column) => column.primary === true);
  const rest = columns.filter((column) => column !== primary);
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ gap: space[2], minWidth: 0 }}>
      {sort ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: space[3] }}>
          {columns
            .filter((column) => column.sortable === true)
            .map((column) => {
              const sorted = sort.key === column.key;
              const title = (
                <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
                  <NativeText style={{ color: sorted ? colors.text.default : colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{column.header}</NativeText>
                  {column.means ? <NativeText style={{ height: 0, opacity: 0 }}>{` (${column.means})`}</NativeText> : null}
                  {sorted ? <Icon name={sort.asc ? "arrowUp" : "arrowDown"} size={14} /> : null}
                </View>
              );
              return column.hint !== undefined ? (
                <HintButton key={column.key} lines={[column.hint]} onPress={() => sort.onSort(column.key)}>
                  {title}
                </HintButton>
              ) : (
                <Pressable key={column.key} accessibilityRole="button" accessibilityState={{ selected: sorted }} onPress={() => sort.onSort(column.key)} style={{ justifyContent: "center", minHeight: target.touch }}>
                  {title}
                </Pressable>
              );
            })}
        </ScrollView>
      ) : null}
      {rows.map((row) => {
        const key = rowKey(row);
        const picked = picks?.picked.includes(key) ?? false;
        const isCurrent = current === key;
        const isOpen = expanded?.key === key;
        const name = primary ? <Cell>{primary.cell(row)}</Cell> : null;
        return (
          <View key={key} style={{ backgroundColor: isCurrent ? colors.app.fill : colors.app.card, borderColor: picked ? colors.border.focus : "transparent", borderRadius: app.cardRadius, borderWidth: borderWidth.focus, gap: space[2], padding: space[4] }}>
            <View style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
              {picks ? (
                <Checkbox
                  label={picks.label(row)}
                  hideLabel
                  checked={picked}
                  disabled={picks.locked || (!picked && (picks.picked.length >= picks.limit || (picks.disabled?.(row) ?? false)))}
                  onChange={() => picks.onToggle(key)}
                />
              ) : null}
              {onOpen ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ expanded: expanded ? isOpen : undefined, selected: isCurrent }}
                  accessibilityLabel={props.openLabel ? props.openLabel(row) : undefined}
                  onPress={() => onOpen(row)}
                  style={{ alignItems: "center", flex: 1, flexDirection: "row", gap: space[2], minHeight: target.touch }}
                >
                  {expanded ? <Icon name={isOpen ? "chevronDown" : "chevronRight"} size={14} /> : null}
                  <InkContext.Provider value={colors.text.default}>{name}</InkContext.Provider>
                </Pressable>
              ) : (
                <View style={{ flex: 1, minWidth: 0 }}>{name}</View>
              )}
            </View>
            {rest.map((column) => (
              <View key={column.key} style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2], justifyContent: "space-between" }}>
                <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{column.header}</NativeText>
                <View style={{ alignItems: column.align === "end" ? "flex-end" : "flex-start", flexShrink: 1 }} accessibilityHint={column.full?.(row)}>
                  <Cell>{column.cell(row)}</Cell>
                </View>
              </View>
            ))}
            {expanded && isOpen ? <View style={{ borderTopColor: colors.app.line, borderTopWidth: borderWidth.thin, paddingTop: space[3] }}>{expanded.detail(row)}</View> : null}
          </View>
        );
      })}
    </View>
  );
}

export interface DiffRow {
  label: string;
  /** One value per column, in the order of `columns`. */
  values: readonly string[];
  differs: boolean;
}

export interface DiffTableProps {
  label: string;
  columns: readonly string[];
  rows: readonly DiffRow[];
  /** A column's name opens it. */
  onOpen?: ((column: string) => void) | undefined;
}

/** A row that differs has a bar, a "≠" and the word for a screen reader; the others are muted. */
export function DiffTable({ label, columns, rows, onOpen }: DiffTableProps) {
  const colors = useColors();
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ minWidth: 0 }}>
      <View style={{ flexDirection: "row" }}>
        <NativeText style={{ color: colors.text.muted, flex: 1.4, fontSize: scale.sm, fontWeight: weights.bold, paddingVertical: space[2] }}>Rule</NativeText>
        {columns.map((column) => (
          <View key={column} style={{ flex: 1, justifyContent: "center" }}>
            {onOpen ? (
              <Pressable accessibilityRole="button" onPress={() => onOpen(column)} style={{ justifyContent: "center", minHeight: target.touch }}>
                <NativeText style={{ color: colors.text.link, fontSize: scale.sm, fontWeight: weights.bold }}>{column}</NativeText>
              </Pressable>
            ) : (
              <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.bold }}>{column}</NativeText>
            )}
          </View>
        ))}
      </View>
      {rows.map((row) => (
        <View
          key={row.label}
          style={{ borderLeftColor: row.differs ? colors.status.warningFill : "transparent", borderLeftWidth: borderWidth.focus, borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row", opacity: row.differs ? 1 : 0.7, paddingVertical: space[2] }}
        >
          <NativeText style={{ color: colors.text.default, flex: 1.4, fontSize: scale.sm }}>
            {row.label}
            {row.differs ? (
              <>
                <NativeText style={{ color: colors.status.warning }}>{" ≠"}</NativeText>
                <NativeText style={{ height: 0, opacity: 0 }}>, differs</NativeText>
              </>
            ) : null}
          </NativeText>
          {row.values.map((value, index) => (
            <NativeText key={columns[index] ?? index} style={{ color: colors.text.default, flex: 1, fontSize: scale.sm }}>
              {value}
            </NativeText>
          ))}
        </View>
      ))}
    </View>
  );
}

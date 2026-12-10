import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, space, target } from "../tokens/tokens";
import { size as scale, useColors, weight as weights } from "./theme";
import { AsText } from "./words";

export interface RowItem {
  id: string;
  /** The row's name: an account, a job, a market. */
  primary: ReactNode;
  /** A line under it. */
  secondary?: ReactNode | undefined;
  /** At the end of the row, after the name: badges and values. It wraps under the name on a narrow row. */
  trailing?: ReactNode | undefined;
  /** The row opens something: the whole row is one button. Its name is the row's own text, then `openLabel`
   * read after it, so the name always contains what is drawn (WCAG 2.5.3). */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
  /** A control of its own under the row (a Halt button): it sits outside the row's button, so a row that opens
   * something can still carry an action that does not open it, and the two targets never touch. */
  action?: ReactNode | undefined;
  /** Where the action sits: under the row (the default, a button with its own line), or at its end, for a
   * dense list where the row has room. */
  actionAt?: "below" | "end" | undefined;
  /** A block under the row across its whole width (a metrics line), outside the row's button. */
  below?: ReactNode | undefined;
}

export interface RowListProps {
  /** The list's name for screen readers. */
  label: string;
  items: readonly RowItem[];
}

function Words({ children, style }: { children: ReactNode; style: object }) {
  return typeof children === "string" || typeof children === "number" ? <NativeText style={style}>{children}</NativeText> : <>{children}</>;
}

/** A list of short rows for a narrow card, where a table would turn into cards: a name, a line under it
 * and the status at the end. */
export function RowList({ label, items }: RowListProps) {
  const colors = useColors();
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ minWidth: 0 }}>
      {items.map((item, at) => {
        const content = (
          <>
            <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
              <Words style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium }}>{item.primary}</Words>
              {item.secondary ? <Words style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.secondary}</Words> : null}
            </View>
            {item.trailing ? <View style={{ alignItems: "flex-end", flexShrink: 1, gap: space[1] }}>
                <AsText tone="muted" size="sm">{item.trailing}</AsText>
              </View> : null}
            {item.onPress && item.openLabel ? <NativeText style={{ height: 0, opacity: 0 }}>{`. ${item.openLabel}`}</NativeText> : null}
          </>
        );
        const frame = { alignItems: "center", flex: 1, flexDirection: "row", gap: space[3], minHeight: target.touch, paddingVertical: space[2] } as const;
        return (
          <View key={item.id} style={{ borderTopColor: colors.border.default, borderTopWidth: at === 0 ? 0 : borderWidth.thin, minWidth: 0 }}>
            <View style={{ alignItems: item.actionAt === "end" ? "center" : "stretch", flexDirection: item.actionAt === "end" ? "row" : "column", gap: space[2] }}>
              {item.onPress ? (
                <Pressable accessibilityRole="button" onPress={item.onPress} style={frame}>
                  {content}
                </Pressable>
              ) : (
                <View style={frame}>{content}</View>
              )}
              {item.action ? <View style={{ alignItems: "flex-start" }}>
                  <AsText>{item.action}</AsText>
                </View> : null}
            </View>
            {item.below ? <View style={{ paddingBottom: space[2] }}>
                <AsText tone="muted" size="sm">{item.below}</AsText>
              </View> : null}
          </View>
        );
      })}
    </View>
  );
}

import type { ReactNode } from "react";
import { Text as NativeText, View } from "react-native";
import { app, borderWidth, space } from "../tokens/tokens";
import { AsText } from "./words";
import { MONO, size as scale, useColors, weight as weights } from "./theme";

export interface SplitPanelProps {
  main: ReactNode;
  side: ReactNode;
  /** A wider side, for things set side by side. */
  wide?: boolean | undefined;
}

/** A main part and a side part: one under the other on the app. */
export function SplitPanel({ main, side }: SplitPanelProps) {
  return (
    <View style={{ gap: space[3], minWidth: 0 }}>
      <View style={{ gap: space[3], minWidth: 0 }}>{main}</View>
      <View style={{ gap: space[3], minWidth: 0 }}>{side}</View>
    </View>
  );
}

export interface SheetProps {
  /** The sheet's name for screen readers: "Rules of binance_spot". */
  label: string;
  /** Its heading; left out where the screen's own title already says it. */
  title?: string | undefined;
  /** Badges and one-line facts beside and under the heading. */
  badges?: ReactNode | undefined;
  summary?: ReactNode | undefined;
  actions?: ReactNode | undefined;
  children: ReactNode;
}

export function Sheet({ label, title, badges, summary, actions, children }: SheetProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ backgroundColor: colors.app.card, borderRadius: app.cardRadius, gap: space[3], minWidth: 0, padding: space[4] }}>
      <View style={{ gap: space[2] }}>
        {title || badges ? (
          <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
            {title ? (
              <NativeText accessibilityRole="header" style={{ color: colors.text.default, fontSize: app.rowTitle, fontWeight: weights.bold }}>
                {title}
              </NativeText>
            ) : null}
            {badges}
          </View>
        ) : null}
        {summary ? <AsText tone="muted">{summary}</AsText> : null}
        {actions ? <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{actions}</View> : null}
      </View>
      <AsText>{children}</AsText>
    </View>
  );
}

export interface FactRow {
  label: string;
  value: ReactNode;
  /** A file name, an id. */
  mono?: boolean | undefined;
  /** The figure the group is read for. */
  strong?: boolean | undefined;
}

export interface FactGroup {
  title: string;
  rows: FactRow[];
  /** Under the rows: a note, a button. */
  after?: ReactNode | undefined;
}

export function Facts({ groups }: { groups: FactGroup[]; headingLevel?: 2 | 3 | undefined }) {
  const colors = useColors();
  return (
    <View style={{ gap: space[4], minWidth: 0 }}>
      {groups.map((group) => (
        <View key={group.title} style={{ gap: space[2] }}>
          <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>
            {group.title}
          </NativeText>
          {group.rows.length > 0 ? (
            <View accessibilityRole="list">
              {group.rows.map((row, at) => (
                <View key={row.label} style={{ alignItems: "flex-start", borderTopColor: colors.app.line, borderTopWidth: at === 0 ? 0 : borderWidth.thin, flexDirection: "row", flexWrap: "wrap", gap: space[3], justifyContent: "space-between", paddingVertical: space[2] }}>
                  <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{row.label}</NativeText>
                  <View style={{ flexShrink: 1, minWidth: 0 }}>
                    {typeof row.value === "string" || typeof row.value === "number" ? (
                      <NativeText style={{ color: colors.text.default, fontFamily: row.mono ? MONO : undefined, fontSize: row.mono ? scale.sm : scale.md, fontWeight: row.strong ? weights.bold : undefined, textAlign: "right" }}>{row.value}</NativeText>
                    ) : (
                      row.value
                    )}
                  </View>
                </View>
              ))}
            </View>
          ) : null}
          {group.after}
        </View>
      ))}
    </View>
  );
}

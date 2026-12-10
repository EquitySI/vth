import { useState, type ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { MONO, size as scale, useColors, weight as weights } from "./theme";
import { space, target } from "../tokens/tokens";
import { Icon } from "./icons";

export interface Fact {
  label: string;
  value: string;
  /** A line under the value: how it was estimated, what it means. */
  note?: string | undefined;
  mono?: boolean | undefined;
}

/** Labels and values, one pair a line, for a narrow side panel. */
export function FactList({ items }: { items: readonly Fact[] }) {
  const colors = useColors();
  return (
    <View accessibilityRole="list" style={{ gap: space[2] }}>
      {items.map((item) => (
        <View key={item.label} style={{ gap: 2 }}>
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.label}</NativeText>
          <NativeText style={{ color: colors.text.default, fontFamily: item.mono ? MONO : undefined, fontSize: item.mono ? scale.sm : scale.md }}>
            {item.value}
            {item.note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{`\n${item.note}`}</NativeText> : null}
          </NativeText>
        </View>
      ))}
    </View>
  );
}

export interface FactSectionProps {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean | undefined;
}

/** A part of a facts panel: a heading that opens and closes what is under it. */
export function FactSection({ title, children, defaultOpen = true }: FactSectionProps) {
  const colors = useColors();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <View style={{ gap: space[1] }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((value) => !value)}
        style={{ alignItems: "center", flexDirection: "row", gap: space[2], minHeight: target.touch }}
      >
        <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
        <NativeText accessibilityRole="header" style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.bold }}>
          {title}
        </NativeText>
      </Pressable>
      {open ? <View style={{ gap: space[2] }}>{children}</View> : null}
    </View>
  );
}

export interface PanesProps {
  main: ReactNode;
  /** Null: no side panel, the main part takes the width. */
  side: ReactNode;
  sideLabel: string;
  /** Beside the main part (the workspace), or under it (the app). */
  placement: "side" | "below";
  /** Under the main part: in two columns where the width holds them. */
  columns?: boolean | undefined;
}

/** A main part and a panel of facts: beside it where there is room, under it otherwise. */
export function Panes({ main, side, sideLabel, placement, columns = false }: PanesProps) {
  const beside = placement === "side";
  return (
    <View style={{ flexDirection: beside ? "row" : "column", gap: space[3], minWidth: 0 }}>
      <View style={{ flex: beside ? 1 : undefined, gap: space[3], minWidth: 0 }}>{main}</View>
      {side ? (
        <View accessibilityLabel={sideLabel} style={{ flexBasis: beside ? 280 : undefined, flexDirection: !beside && columns ? "row" : "column", flexWrap: "wrap", gap: space[3], minWidth: 0 }}>
          {side}
        </View>
      ) : null}
    </View>
  );
}

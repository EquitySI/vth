import { useState } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { shadow, size as scale, useColors } from "./theme";

export interface CoverageBarProps {
  /** What the bar says in words, for screen readers: "Covers 2026-01-01 to 2026-12-05". */
  label: string;
  /** Where the covered span starts and ends inside the whole span, 0 to 1. */
  from: number;
  to: number;
}

/** A bar over a time span with the part that has data filled: the coverage of a series inside the store.
 * The dates are always written beside it, so the bar is a picture of words, never the only carrier. Pressing it
 * shows the words over it. */
export function CoverageBar({ label, from, to }: CoverageBarProps) {
  const colors = useColors();
  const [shown, setShown] = useState(false);
  const start = Math.max(0, Math.min(1, from));
  const end = Math.max(start, Math.min(1, to));
  return (
    <View style={{ minWidth: 0 }}>
      <Pressable
        accessibilityRole="image"
        accessibilityLabel={label}
        onPress={() => setShown((value) => !value)}
        onLongPress={() => setShown(true)}
        onBlur={() => setShown(false)}
        style={{ justifyContent: "center", minHeight: target.touch }}
      >
        <View style={{ backgroundColor: colors.bg.hover, borderColor: colors.border.default, borderRadius: radius.pill, borderWidth: borderWidth.thin, height: 10, overflow: "hidden" }}>
          <View style={{ backgroundColor: colors.status.infoFill, height: 10, left: `${start * 100}%`, position: "absolute", width: `${(end - start) * 100}%` }} />
        </View>
      </Pressable>
      {shown ? (
        <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, padding: space[2], ...shadow.popover }}>
          <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{label}</NativeText>
        </View>
      ) : null}
    </View>
  );
}

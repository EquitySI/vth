import { Text as NativeText, View } from "react-native";
import { borderWidth, radius, space } from "../tokens/tokens";
import { MONO, size as scale, useColors } from "./theme";

export interface CodeDisplayProps {
  /** What the code is for, read before the code: "Pairing code". */
  label: string;
  /** The characters, grouped as they are typed: ABCD-EFGH. */
  value: string;
}

/** A short code a person reads off one screen and types on another: large, monospaced, spaced out, and
 * selected whole by a long press. */
export function CodeDisplay({ label, value }: CodeDisplayProps) {
  const colors = useColors();
  return (
    <View
      accessible
      accessibilityLabel={`${label} ${value.split("").join(" ")}`}
      style={{ alignItems: "center", backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.lg, borderWidth: borderWidth.thin, gap: space[1], padding: space[4] }}
    >
      <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{label}</NativeText>
      <NativeText selectable translate="no" style={{ color: colors.text.default, fontFamily: MONO, fontSize: scale.xxl, letterSpacing: 4 }}>
        {value}
      </NativeText>
    </View>
  );
}

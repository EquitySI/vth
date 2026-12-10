import { Text as NativeText, View } from "react-native";
import { radius, space } from "../tokens/tokens";
import { size as scale, useColors } from "./theme";

// How much of a limit is used, as a bar with the same said in words under it (a measure, not the progress of a task).

export interface MeterProps {
  label: string;
  value: number;
  max: number;
  /** The measure in words: "302.9 of 500 MB". Drawn, and read as the bar's value. */
  text: string;
}

export function Meter({ label, value, max, text }: MeterProps) {
  const colors = useColors();
  const share = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  return (
    <View style={{ gap: space[1] }}>
      <View
        accessibilityRole="progressbar"
        accessibilityLabel={label}
        accessibilityValue={{ min: 0, max, now: Math.max(0, Math.min(max, value)), text }}
        style={{ backgroundColor: colors.bg.hover, borderRadius: radius.pill, height: 6, overflow: "hidden" }}
      >
        <View style={{ backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: 6, width: `${share * 100}%` }} />
      </View>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{text}</NativeText>
    </View>
  );
}

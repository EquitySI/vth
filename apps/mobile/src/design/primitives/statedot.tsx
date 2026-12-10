import { Text as NativeText, View } from "react-native";
import { radius, space } from "../tokens/tokens";
import { size as scale, useColors } from "./theme";

export interface StateDotProps {
  /** What the dot says, read out and shown on a long press: "In memory". */
  label: string;
}

/** A small dot beside a figure that marks one state of it. The screen says what it means near the table. */
export function StateDot({ label }: StateDotProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} accessible style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      <View accessible={false} style={{ backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: 6, width: 6 }} />
      <View style={{ height: 1, overflow: "hidden", position: "absolute", width: 1 }}>
        <NativeText style={{ fontSize: scale.xs }}>{label}</NativeText>
      </View>
    </View>
  );
}

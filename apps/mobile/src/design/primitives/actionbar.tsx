import type { ReactNode } from "react";
import { View } from "react-native";
import { borderWidth, space } from "../tokens/tokens";
import { shadow, useColors } from "./theme";

export interface ActionBarProps {
  /** What the bar is for: screen readers announce it as the group's name. */
  label: string;
  children: ReactNode;
}

/** The bar a list keeps in view while it scrolls: what is picked and the action on it (a select mode).
 * It is the last thing of the screen, so it never hides a row; on a phone it sits above the tab bar. */
export function ActionBar({ label, children }: ActionBarProps) {
  const colors = useColors();
  return (
    <View
      accessibilityRole="toolbar"
      accessibilityLabel={label}
      style={{
        alignItems: "center",
        backgroundColor: colors.app.card,
        borderColor: colors.app.line,
        borderTopWidth: borderWidth.thin,
        flexDirection: "row",
        flexWrap: "wrap",
        gap: space[3],
        justifyContent: "space-between",
        paddingHorizontal: space[4],
        paddingVertical: space[3],
        ...shadow.sheet,
      }}
    >
      {children}
    </View>
  );
}

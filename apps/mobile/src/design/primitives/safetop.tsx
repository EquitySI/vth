import { useMemo, type ReactNode } from "react";
import { View } from "react-native";
import { SafeAreaInsetsContext, useSafeAreaInsets } from "react-native-safe-area-context";

/** The one place that keeps the app below the status bar. What is inside sees no top inset, so a header of the
 * navigator does not leave the same space a second time. */
export function SafeTop({ color, children }: { color: string; children: ReactNode }) {
  const insets = useSafeAreaInsets();
  const below = useMemo(() => ({ ...insets, top: 0 }), [insets]);
  return (
    <SafeAreaInsetsContext.Provider value={below}>
      <View style={{ backgroundColor: color, flex: 1, paddingTop: insets.top }}>{children}</View>
    </SafeAreaInsetsContext.Provider>
  );
}

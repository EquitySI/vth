import { createContext, useContext, useMemo, type ReactNode } from "react";
import { View } from "react-native";
import { SafeAreaInsetsContext, useSafeAreaInsets, type EdgeInsets } from "react-native-safe-area-context";

const NONE: EdgeInsets = { top: 0, right: 0, bottom: 0, left: 0 };

/** The device's own edges: the status bar, the home indicator and the sides of a phone in landscape. */
const EdgesContext = createContext<EdgeInsets | null>(null);

/** The device's edges, for what is drawn over the whole window: a sheet. What is inside the page reads the safe area
 * instead, which counts only the edges nothing around it has kept clear of yet. */
export function useEdges(): EdgeInsets {
  const inside = useContext(SafeAreaInsetsContext);
  return useContext(EdgesContext) ?? inside ?? NONE;
}

/** The edges that are still to be kept clear of here. */
export function useInsetsLeft(): EdgeInsets {
  return useContext(SafeAreaInsetsContext) ?? NONE;
}

/** What is inside has every edge kept clear of. */
export function InsideEdges({ children }: { children: ReactNode }) {
  return <SafeAreaInsetsContext.Provider value={NONE}>{children}</SafeAreaInsetsContext.Provider>;
}

/** The one place that keeps the app below the status bar. What is inside sees no top inset, so a header of the
 * navigator does not leave the same space a second time. */
export function SafeTop({ color, children }: { color: string; children: ReactNode }) {
  const insets = useSafeAreaInsets();
  const below = useMemo(() => ({ ...insets, top: 0 }), [insets]);
  return (
    <EdgesContext.Provider value={insets}>
      <SafeAreaInsetsContext.Provider value={below}>
        <View style={{ backgroundColor: color, flex: 1, paddingTop: insets.top }}>{children}</View>
      </SafeAreaInsetsContext.Provider>
    </EdgesContext.Provider>
  );
}

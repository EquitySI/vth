import type { ReactNode } from "react";
import { View } from "react-native";
import { space } from "../tokens/tokens";
import { EmptyState, type EmptyStateProps } from "./feedback";

/** What stands where nothing is open or nothing is listed: the one empty state of the app, in the middle of its room. */
export function PaneHint(props: Omit<EmptyStateProps, "headingLevel"> & { children?: ReactNode | undefined }) {
  return (
    <View testID="pane-hint" style={{ alignItems: "center", flexGrow: 1, justifyContent: "center", padding: space[6] }}>
      <EmptyState {...props} />
    </View>
  );
}

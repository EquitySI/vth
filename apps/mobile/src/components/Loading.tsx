import React from "react";
import { View, Text, ActivityIndicator, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";

export interface LoadingProps {
  title?: string;
  testID?: string;
}

export function Loading({ title = "Loading...", testID }: LoadingProps) {
  const { colors, typography, spacing } = useTheme();

  return (
    <View
      style={[styles.container, { padding: spacing.xl }]}
      testID={testID}
      accessibilityLabel={title}
    >
      <ActivityIndicator size="large" color={colors.primary} testID="loading-indicator" />
      {title ? (
        <Text
          style={[
            styles.title,
            typography.body,
            { color: colors.textSecondary, marginTop: spacing.md },
          ]}
        >
          {title}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: "center",
    justifyContent: "center",
    flex: 1,
  },
  title: {
    textAlign: "center",
  },
});

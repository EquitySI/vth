import React from "react";
import { View, Text, ActivityIndicator, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";
import { useI18n } from "../i18n";

export interface LoadingProps {
  title?: string;
  testID?: string;
}

export function Loading({ title, testID }: LoadingProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const resolvedTitle = title ?? t.common.loading;

  return (
    <View
      style={[styles.container, { padding: spacing.xl }]}
      testID={testID}
      accessibilityLabel={resolvedTitle}
    >
      <ActivityIndicator size="large" color={colors.primary} testID="loading-indicator" />
      {resolvedTitle ? (
        <Text
          style={[
            styles.title,
            typography.body,
            { color: colors.textSecondary, marginTop: spacing.md },
          ]}
        >
          {resolvedTitle}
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

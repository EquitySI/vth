import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";

export interface EmptyStateProps {
  title: string;
  description?: string;
  testID?: string;
}

export function EmptyState({ title, description, testID }: EmptyStateProps) {
  const { colors, typography, spacing } = useTheme();

  return (
    <View style={[styles.container, { padding: spacing.xl }]} testID={testID}>
      <Text
        style={[
          styles.title,
          typography.heading,
          { color: colors.text, fontWeight: "600" },
        ]}
      >
        {title}
      </Text>
      {description ? (
        <Text
          style={[
            styles.description,
            typography.body,
            { color: colors.textSecondary, marginTop: spacing.sm },
          ]}
        >
          {description}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 32,
  },
  title: {
    textAlign: "center",
  },
  description: {
    textAlign: "center",
  },
});

import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";
import { useI18n } from "../i18n";
import { Button } from "./Button";

export interface ErrorStateProps {
  message: string;
  problems?: string[];
  onRetry?: () => void;
  testID?: string;
}

export function ErrorState({
  message,
  problems = [],
  onRetry,
  testID,
}: ErrorStateProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();

  return (
    <View style={[styles.container, { padding: spacing.lg }]} testID={testID}>
      <Text
        style={[
          styles.message,
          typography.body,
          { color: colors.danger, fontWeight: "600" },
        ]}
      >
        {message}
      </Text>
      {problems.length > 0 && (
        <View style={[styles.problemsList, { marginTop: spacing.sm }]}>
          {problems.map((problem, idx) => (
            <Text
              key={idx}
              style={[
                styles.problemItem,
                typography.caption,
                { color: colors.textSecondary },
              ]}
            >
              • {problem}
            </Text>
          ))}
        </View>
      )}
      {onRetry && (
        <View style={{ marginTop: spacing.md }}>
          <Button title={t.common.retry} onPress={onRetry} variant="outline" />
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: "center",
    justifyContent: "center",
  },
  message: {
    textAlign: "center",
  },
  problemsList: {
    width: "100%",
  },
  problemItem: {
    marginVertical: 2,
  },
});

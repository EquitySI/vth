import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";
import { useI18n } from "../i18n";
import { Card } from "./Card";

export interface PlaceholderProps {
  title: string;
  testID?: string;
}

export function Placeholder({ title, testID }: PlaceholderProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();

  return (
    <Card testID={testID} style={{ margin: spacing.md }}>
      <View style={styles.container}>
        <Text
          style={[
            styles.title,
            typography.heading,
            { color: colors.text, fontWeight: "600" },
          ]}
        >
          {title}
        </Text>
        <Text
          style={[
            styles.description,
            typography.caption,
            { color: colors.textSecondary, marginTop: spacing.xs },
          ]}
        >
          {t.common.placeholderDescription}
        </Text>
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 16,
    alignItems: "center",
    justifyContent: "center",
  },
  title: {
    textAlign: "center",
  },
  description: {
    textAlign: "center",
  },
});

import React from "react";
import { View, StyleSheet, type ViewStyle } from "react-native";
import { useTheme } from "../theme/ThemeProvider";

export interface CardProps {
  children: React.ReactNode;
  style?: ViewStyle;
  testID?: string;
  accessibilityLabel?: string;
}

export function Card({ children, style, testID, accessibilityLabel }: CardProps) {
  const { colors, spacing } = useTheme();

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: colors.surface,
          borderColor: colors.border,
          padding: spacing.md,
        },
        style,
      ]}
      testID={testID}
      accessibilityLabel={accessibilityLabel}
    >
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderRadius: 12,
    borderWidth: 1,
    marginVertical: 6,
  },
});

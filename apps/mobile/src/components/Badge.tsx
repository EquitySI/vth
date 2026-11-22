import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";

export interface BadgeProps {
  label: string;
  subtitle?: string;
  color?: "neutral" | "green" | "amber" | "red";
  accessibilityLabel?: string;
  testID?: string;
}

export function Badge({
  label,
  subtitle,
  color = "neutral",
  accessibilityLabel,
  testID,
}: BadgeProps) {
  const { colors, typography, spacing } = useTheme();

  const getColorStyles = () => {
    switch (color) {
      case "green":
        return {
          bg: colors.successBg,
          text: colors.success,
        };
      case "amber":
        return {
          bg: colors.warningBg,
          text: colors.warning,
        };
      case "red":
        return {
          bg: colors.dangerBg,
          text: colors.danger,
        };
      case "neutral":
      default:
        return {
          bg: colors.neutralBadgeBg,
          text: colors.neutralBadge,
        };
    }
  };

  const scheme = getColorStyles();
  const a11y = accessibilityLabel || (subtitle ? `${label}: ${subtitle}` : label);

  return (
    <View style={styles.container} testID={testID} accessibilityLabel={a11y}>
      <View
        style={[
          styles.badge,
          {
            backgroundColor: scheme.bg,
            paddingHorizontal: spacing.sm,
            paddingVertical: spacing.xs,
          },
        ]}
      >
        <Text
          style={[
            styles.label,
            typography.caption,
            { color: scheme.text, fontWeight: "600" },
          ]}
        >
          {label}
        </Text>
      </View>
      {subtitle ? (
        <Text
          style={[
            styles.subtitle,
            typography.caption,
            { color: colors.textSecondary, marginTop: 2 },
          ]}
        >
          {subtitle}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignSelf: "flex-start",
  },
  badge: {
    borderRadius: 6,
    alignSelf: "flex-start",
  },
  label: {
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  subtitle: {
    fontSize: 12,
  },
});

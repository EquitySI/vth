import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";
import { useI18n } from "../i18n";
import { Button } from "./Button";

export interface BannerProps {
  message: string;
  type?: "info" | "warning" | "error";
  onAction?: () => void;
  actionLabel?: string;
  testID?: string;
}

export function Banner({
  message,
  type = "info",
  onAction,
  actionLabel,
  testID,
}: BannerProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const resolvedActionLabel = actionLabel ?? t.common.retry;

  const getStyles = () => {
    switch (type) {
      case "error":
        return {
          bg: colors.dangerBg,
          text: colors.danger,
        };
      case "warning":
        return {
          bg: colors.warningBg,
          text: colors.warning,
        };
      case "info":
      default:
        return {
          bg: colors.infoBg,
          text: colors.info,
        };
    }
  };

  const scheme = getStyles();

  return (
    <View
      style={[
        styles.banner,
        {
          backgroundColor: scheme.bg,
          paddingHorizontal: spacing.md,
          paddingVertical: spacing.sm,
        },
      ]}
      testID={testID}
      accessibilityRole="alert"
    >
      <Text
        style={[
          styles.text,
          typography.body,
          { color: scheme.text, fontWeight: "500", flex: 1 },
        ]}
      >
        {message}
      </Text>
      {onAction ? (
        <Button
          title={resolvedActionLabel}
          onPress={onAction}
          variant="outline"
          style={{ minHeight: 36, paddingHorizontal: spacing.sm }}
          textStyle={{ fontSize: 13 }}
        />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  text: {
    marginRight: 8,
  },
});

import React from "react";
import { Text, StyleSheet, type TextStyle } from "react-native";
import { useTheme } from "../theme/ThemeProvider";

export interface MonoTextProps {
  children: React.ReactNode;
  selectable?: boolean;
  style?: TextStyle;
  testID?: string;
}

export function MonoText({
  children,
  selectable = true,
  style,
  testID,
}: MonoTextProps) {
  const { colors, typography } = useTheme();

  return (
    <Text
      selectable={selectable}
      testID={testID}
      style={[
        styles.mono,
        typography.code,
        { color: colors.text },
        style,
      ]}
    >
      {children}
    </Text>
  );
}

const styles = StyleSheet.create({
  mono: {
    fontFamily: "monospace",
  },
});

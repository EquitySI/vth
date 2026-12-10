/**
 * The bell of the Home header (Spec 30 section 14.9): the unread count as a badge in the colour of
 * the worst unread severity, and a press opens `/alerts`. It reads the counts the app shell polls
 * and polls nothing itself. With a PC that runs a vth without alerts it shows nothing.
 */
import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useAlertBadge } from "./badge";

export function Bell() {
  const badge = useAlertBadge();
  const router = useRouter();
  const { colors, typography, minTouchTarget } = useTheme();
  if (badge === null) {
    return null;
  }
  return (
    <TouchableOpacity
      testID="alerts-bell"
      accessibilityRole="button"
      accessibilityLabel={badge.label}
      activeOpacity={0.7}
      onPress={() => router.push("/alerts")}
      style={[
        styles.bell,
        { minWidth: minTouchTarget, minHeight: minTouchTarget },
        badge.dimmed ? styles.dimmed : null,
      ]}
    >
      <Text style={[styles.glyph, { color: colors.text }]} importantForAccessibility="no">
        {"🔔"}
      </Text>
      {badge.text !== undefined ? (
        <View
          testID="alerts-bell-badge"
          accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
          style={[styles.badge, { backgroundColor: badge.background }]}
        >
          <Text style={[typography.caption, styles.badgeText, { color: badge.foreground }]}>
            {badge.text}
          </Text>
        </View>
      ) : null}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  bell: {
    alignItems: "center",
    justifyContent: "center",
  },
  dimmed: {
    opacity: 0.5,
  },
  glyph: {
    fontSize: 22,
  },
  badge: {
    position: "absolute",
    top: 4,
    right: 2,
    minWidth: 20,
    height: 20,
    borderRadius: 10,
    paddingHorizontal: 5,
    alignItems: "center",
    justifyContent: "center",
  },
  badgeText: {
    fontWeight: "700",
    fontSize: 11,
    lineHeight: 14,
  },
});

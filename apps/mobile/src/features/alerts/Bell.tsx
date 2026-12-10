/**
 * The bell of the Home header (Spec 30 section 14.9): the unread count as a badge in the colour of
 * the worst unread severity, and a press opens `/alerts`. It reads the counts the app shell polls
 * and polls nothing itself. With a PC that runs a vth without alerts it shows nothing.
 */
import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useRouter } from "expo-router";
import Svg, { Path } from "react-native-svg";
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
      <Svg width={24} height={24} viewBox="0 0 24 24" accessibilityElementsHidden importantForAccessibility="no">
        <Path
          fill={colors.text}
          d="M12 22c1.1 0 2-.9 2-2h-4c0 1.1.89 2 2 2zm6-6v-5c0-3.07-1.64-5.64-4.5-6.32V4c0-.83-.67-1.5-1.5-1.5s-1.5.67-1.5 1.5v.68C7.63 5.36 6 7.92 6 11v5l-2 2v1h16v-1l-2-2z"
        />
      </Svg>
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

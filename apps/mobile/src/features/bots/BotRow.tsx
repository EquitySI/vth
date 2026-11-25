import React from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import type { BotInfo } from "../../api/types";
import { MonoText } from "../../components/MonoText";
import { Badge } from "../../components/Badge";

export interface BotRowProps {
  bot: BotInfo;
  isHead?: boolean;
  onPress: () => void;
  testID?: string;
}

export function BotRow({ bot, isHead, onPress, testID }: BotRowProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();

  const initial = (bot.name || bot.id || "?").trim().charAt(0).toUpperCase();

  const harnessText = bot.harness?.name
    ? bot.harness.model
      ? `${bot.harness.name} · ${bot.harness.model}`
      : bot.harness.name
    : t.bots.defaultHarness;

  const rowTestID = testID || `bot-row-${bot.id}`;

  return (
    <TouchableOpacity
      onPress={onPress}
      activeOpacity={0.7}
      accessibilityRole="button"
      accessibilityLabel={`${bot.name}, ${bot.id}${isHead ? ", Head" : ""}${!bot.enabled ? ", Disabled" : ""}`}
      testID={rowTestID}
      style={[
        styles.container,
        {
          backgroundColor: colors.surface,
          borderBottomColor: colors.border,
          minHeight: minTouchTarget,
          paddingVertical: spacing.sm,
          paddingHorizontal: spacing.md,
        },
      ]}
    >
      {/* Circle Avatar with First Letter */}
      <View
        style={[
          styles.avatar,
          {
            backgroundColor: colors.surfaceSubtle,
            borderColor: colors.border,
          },
        ]}
        testID={`bot-avatar-${bot.id}`}
      >
        <Text style={[styles.avatarText, typography.heading, { color: colors.primary }]}>
          {initial}
        </Text>
      </View>

      {/* Bot Details */}
      <View style={[styles.details, { marginLeft: spacing.md }]}>
        <View style={styles.nameRow}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600", flexShrink: 1 },
            ]}
            numberOfLines={1}
          >
            {bot.name}
          </Text>
          <View style={styles.badgeGroup}>
            {isHead ? (
              <Badge
                label={t.bots.head}
                color="amber"
                testID={`head-badge-${bot.id}`}
              />
            ) : null}
            {!bot.enabled ? (
              <Badge
                label={t.bots.disabled}
                color="neutral"
                testID={`disabled-badge-${bot.id}`}
              />
            ) : null}
          </View>
        </View>

        <View style={styles.subRow}>
          <MonoText style={{ color: colors.textSecondary, fontSize: 13 }}>
            {bot.id}
          </MonoText>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginLeft: spacing.sm },
            ]}
          >
            {harnessText}
          </Text>
        </View>
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: "row",
    alignItems: "center",
    borderBottomWidth: StyleSheet.hairlineWidth,
  },
  avatar: {
    width: 40,
    height: 40,
    borderRadius: 20,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: {
    fontWeight: "700",
  },
  details: {
    flex: 1,
    justifyContent: "center",
  },
  nameRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  badgeGroup: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    marginLeft: 8,
  },
  subRow: {
    flexDirection: "row",
    alignItems: "center",
    marginTop: 2,
  },
});

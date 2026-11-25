import React from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import Svg, { Path } from "react-native-svg";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import type { BotInfo } from "../../api/types";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";

export interface FatherCardProps {
  bot?: BotInfo | null;
  onPress: () => void;
  testID?: string;
}

export function FatherCard({ bot, onPress, testID = "father-card" }: FatherCardProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();

  const harnessText = bot?.harness?.name
    ? bot.harness.model
      ? `${bot.harness.name} · ${bot.harness.model}`
      : bot.harness.name
    : t.bots.defaultHarness;

  return (
    <TouchableOpacity
      onPress={onPress}
      activeOpacity={0.7}
      accessibilityRole="button"
      accessibilityLabel={t.bots.chiefOfStaffA11y}
      testID={testID}
      style={[styles.touchable, { minHeight: minTouchTarget }]}
    >
      <Card style={styles.card}>
        <View style={styles.headerRow}>
          <View style={styles.titleRow}>
            <View style={[styles.iconContainer, { backgroundColor: colors.warningBg }]}>
              <Svg
                width={20}
                height={20}
                viewBox="0 0 24 24"
                fill="none"
                stroke={colors.warning}
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                testID="crown-icon"
              >
                <Path d="m2 4 3 12h14l3-12-6 7-4-7-4 7-6-7zm3 16h14" />
              </Svg>
            </View>
            <View style={{ marginLeft: spacing.sm }}>
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "700" },
                ]}
              >
                {t.bots.chiefOfStaff}
              </Text>
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary, marginTop: 2 },
                ]}
              >
                {t.bots.chiefOfStaffSubtitle}
              </Text>
            </View>
          </View>
          <Badge label={t.bots.chiefOfStaff} color="amber" testID="father-badge" />
        </View>

        <View style={[styles.footerRow, { marginTop: spacing.sm }]}>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {harnessText}
          </Text>
          <Text style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}>
            {t.bots.chatArrow}
          </Text>
        </View>
      </Card>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  touchable: {
    marginVertical: 4,
  },
  card: {
    marginVertical: 0,
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  titleRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  iconContainer: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  footerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});

import React from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import type { ScheduleInfo } from "../../api/types";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { localTime, statusColor, statusLabel } from "./schedules";

export interface ScheduleRowProps {
  schedule: ScheduleInfo;
  onPress: () => void;
}

export function ScheduleRow({ schedule, onPress }: ScheduleRowProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();

  return (
    <TouchableOpacity
      onPress={onPress}
      activeOpacity={0.7}
      accessibilityRole="button"
      accessibilityLabel={`Schedule: ${schedule.name}`}
      testID={`schedule-row-${schedule.id}`}
      style={{ minHeight: minTouchTarget }}
    >
      <Card>
        <View style={styles.headerRow}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600", flexShrink: 1 },
            ]}
            numberOfLines={1}
            testID={`schedule-name-${schedule.id}`}
          >
            {schedule.name}
          </Text>
          <Badge
            label={statusLabel(schedule.status)}
            color={statusColor(schedule.status)}
            testID={`schedule-status-${schedule.id}`}
          />
        </View>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginTop: spacing.xs },
          ]}
          numberOfLines={1}
        >
          {schedule.trigger_text}
        </Text>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginTop: spacing.xs },
          ]}
          testID={`schedule-next-${schedule.id}`}
        >
          {schedule.next_run_at
            ? `Next: ${localTime(schedule.next_run_at)}`
            : "Not scheduled"}
        </Text>
      </Card>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});

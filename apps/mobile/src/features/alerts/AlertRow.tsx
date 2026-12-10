/**
 * One alert in the list (Spec 30 section 14.9): the severity's glyph and word, the subject, up to
 * four lines of the message, the local time, `x2` above one event, and a dot while unread. A row
 * whose link the app has no route for says "Open this on the PC" (Spec 16 section 15).
 */
import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";
import type { Alert } from "../../api/types";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme/ThemeProvider";
import { formatTime } from "../runs/format";
import { countMark, severityWord } from "./format";
import { SeverityIcon } from "./SeverityIcon";
import { appRouteOf } from "./links";
import { useSeverityColor } from "./severityColor";

export interface AlertRowProps {
  alert: Alert;
  /** Arrived while the list was open. */
  fresh?: boolean;
  /** The alert in the tablet's detail. */
  selected?: boolean;
  /** The last list of a connection that is down. */
  dimmed?: boolean;
  /** A tablet: a tap shows the detail beside the list. */
  tablet?: boolean;
  onPress: (id: string) => void;
}

export function AlertRow({ alert, fresh = false, selected = false, dimmed = false, tablet = false, onPress }: AlertRowProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const severityColor = useSeverityColor();
  const word = severityWord(t, alert.severity);
  const mark = countMark(alert);
  const opens = appRouteOf(alert.link) !== null;
  const unread = !alert.read;
  const hint = tablet ? t.alerts.rowShowsDetails : opens ? t.alerts.rowOpens : t.alerts.rowMarksRead;
  const label = [word, alert.subject, mark, unread ? t.alerts.unread : null].filter(Boolean).join(", ");

  return (
    <TouchableOpacity
      testID={`alert-row-${alert.id}`}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ selected }}
      activeOpacity={0.7}
      onPress={() => onPress(alert.id)}
      style={[
        styles.row,
        {
          minHeight: minTouchTarget,
          backgroundColor: selected ? colors.surfaceSubtle : colors.surface,
          borderColor: selected ? colors.primary : colors.border,
          padding: spacing.md,
          opacity: dimmed ? 0.5 : 1,
        },
      ]}
    >
      <View style={styles.top}>
        <View style={styles.severity}>
          <SeverityIcon severity={alert.severity} color={severityColor(alert.severity)} />
          <Text
            testID={`alert-severity-${alert.id}`}
            style={[typography.caption, { color: severityColor(alert.severity), fontWeight: "700", marginLeft: spacing.xs }]}
          >
            {word}
          </Text>
        </View>
        <View style={styles.marks}>
          {fresh ? (
            <Text style={[typography.caption, { color: colors.info, fontWeight: "700", marginRight: spacing.sm }]}>
              {t.alerts.newAlert}
            </Text>
          ) : null}
          {mark ? (
            <Text
              testID={`alert-count-${alert.id}`}
              style={[typography.caption, { color: colors.textSecondary, marginRight: spacing.sm }]}
            >
              {mark}
            </Text>
          ) : null}
          {unread ? (
            <View
              testID={`alert-unread-${alert.id}`}
              style={[styles.dot, { backgroundColor: colors.primary }]}
            />
          ) : null}
        </View>
      </View>
      <Text
        style={[typography.body, { color: colors.text, fontWeight: unread ? "700" : "400", marginTop: spacing.xs }]}
      >
        {alert.subject}
      </Text>
      <Text
        numberOfLines={4}
        style={[typography.caption, { color: colors.textSecondary, marginTop: spacing.xs }]}
      >
        {alert.message}
      </Text>
      <View style={[styles.top, { marginTop: spacing.sm }]}>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>{formatTime(alert.time)}</Text>
        {!tablet && !opens ? (
          <Text
            testID={`alert-open-on-pc-${alert.id}`}
            style={[typography.caption, { color: colors.textSecondary, fontStyle: "italic" }]}
          >
            {t.alerts.openOnPc}
          </Text>
        ) : null}
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  row: {
    borderWidth: 1,
    borderRadius: 12,
    marginVertical: 4,
  },
  top: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  severity: {
    flexDirection: "row",
    alignItems: "center",
  },
  marks: {
    flexDirection: "row",
    alignItems: "center",
  },
  dot: {
    width: 10,
    height: 10,
    borderRadius: 5,
  },
});

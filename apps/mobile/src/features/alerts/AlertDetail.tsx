/**
 * One alert in full, for the tablet's right pane (Spec 30 section 14.9): its message, its time,
 * its `details` as label and value lines, and Open for its link. A link the app has no route for
 * says "Open this on the PC" in place of Open.
 */
import React from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import type { Alert } from "../../api/types";
import { Button } from "../../components/Button";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme/ThemeProvider";
import { formatTime } from "../runs/format";
import { countMark, detailLines, severityWord } from "./format";
import { SeverityIcon } from "./SeverityIcon";
import { appRouteOf } from "./links";
import { useSeverityColor } from "./severityColor";

export interface AlertDetailProps {
  alert: Alert;
  /** The last list of a connection that is down: the text is quiet. */
  dimmed?: boolean;
  onOpen: () => void;
}

export function AlertDetail({ alert, dimmed = false, onOpen }: AlertDetailProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const severityColor = useSeverityColor();
  const mark = countMark(alert);
  const opens = appRouteOf(alert.link) !== null;
  const lines = detailLines(t, alert);
  const text = dimmed ? colors.textSecondary : colors.text;

  return (
    <ScrollView
      testID="alert-detail"
      contentContainerStyle={{ padding: spacing.md }}
      style={{ backgroundColor: colors.background }}
    >
      <View style={styles.severity}>
        <SeverityIcon severity={alert.severity} color={severityColor(alert.severity)} size={16} />
        <Text
          style={[typography.caption, { color: severityColor(alert.severity), fontWeight: "700", marginLeft: spacing.xs }]}
        >
          {`${severityWord(t, alert.severity)}  ·  ${alert.read ? t.alerts.read : t.alerts.unread}`}
        </Text>
      </View>
      <Text style={[typography.title, { color: text, marginTop: spacing.xs }]}>{alert.subject}</Text>
      <Text
        testID="alert-detail-message"
        style={[typography.body, { color: text, marginTop: spacing.md }]}
      >
        {alert.message}
      </Text>

      <View style={[styles.lines, { borderColor: colors.border, marginTop: spacing.md }]}>
        <Line label={t.alerts.detailTime} value={formatTime(alert.time)} testID="alert-detail-time" />
        {mark ? <Line label={t.alerts.detailEvents} value={String(alert.count)} /> : null}
        {lines.map((line) => (
          <Line key={line.key} label={line.label} value={line.value} testID={`alert-detail-${line.key}`} />
        ))}
      </View>

      <View style={{ marginTop: spacing.md }}>
        {opens ? (
          <Button testID="alert-detail-open" title={t.alerts.detailOpen} onPress={onOpen} />
        ) : (
          <Text testID="alert-detail-open-on-pc" style={[typography.body, { color: colors.textSecondary }]}>
            {t.alerts.openOnPc}
          </Text>
        )}
      </View>
    </ScrollView>
  );
}

function Line({ label, value, testID }: { label: string; value: string; testID?: string }) {
  const { colors, typography, spacing } = useTheme();
  return (
    <View
      testID={testID}
      accessible
      accessibilityLabel={`${label}: ${value}`}
      style={[styles.line, { paddingVertical: spacing.sm, borderColor: colors.border }]}
    >
      <Text style={[typography.caption, { color: colors.textSecondary, flex: 1 }]}>{label}</Text>
      <Text style={[typography.body, { color: colors.text, flex: 2 }]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  severity: {
    flexDirection: "row",
    alignItems: "center",
  },
  lines: {
    borderTopWidth: 1,
  },
  line: {
    flexDirection: "row",
    borderBottomWidth: 1,
  },
});

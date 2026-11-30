import React, { useEffect, useState } from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { isFinal, type Turn } from "./reducer";

const seconds = (from: number, to: number) => Math.max(0, Math.round((to - from) / 1000));

/**
 * The row under a turn, the same states as the web chat: "Sending…", "Working for Ns", then
 * "Worked for Ns"; a failed turn says "Not sent" with the error as the CLI gave it and Retry.
 */
export function TurnStatus({ turn, onRetry }: { turn: Turn; onRetry: () => void }) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const active = !isFinal(turn);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);

  if (turn.startedAt === null) return null;
  const n = seconds(turn.startedAt, turn.endedAt ?? now);
  const label = turn.phase === "sending" ? t.chat.sending : active ? t.chat.workingFor(n) : t.chat.workedFor(n);

  return (
    <View style={{ marginBottom: spacing.md }} testID="turn-status" accessibilityLabel={turn.phase}>
      <Text style={[typography.caption, { color: colors.textSecondary }]} testID="turn-status-label">
        {label}
      </Text>
      {turn.phase === "failed" ? (
        <View style={{ marginTop: spacing.xs }}>
          <Text style={[typography.caption, { color: colors.danger, fontWeight: "700" }]} testID="turn-not-sent">
            {t.chat.notSent}
          </Text>
          {turn.error ? (
            <Text style={[typography.body, { color: colors.danger, fontWeight: "600" }]} testID="chat-error-message">
              {turn.error}
            </Text>
          ) : null}
          <TouchableOpacity
            onPress={onRetry}
            accessibilityRole="button"
            accessibilityLabel="Retry sending message"
            testID="retry-button"
            style={[
              styles.retryButton,
              {
                backgroundColor: colors.surfaceSubtle,
                borderColor: colors.border,
                minHeight: minTouchTarget,
                marginTop: spacing.sm,
              },
            ]}
          >
            <Text style={[typography.body, { color: colors.primary, fontWeight: "600" }]}>{t.common.retry}</Text>
          </TouchableOpacity>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  retryButton: {
    alignSelf: "flex-start",
    justifyContent: "center",
    paddingHorizontal: 16,
    borderWidth: 1,
    borderRadius: 8,
  },
});

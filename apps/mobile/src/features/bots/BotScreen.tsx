import React, { useCallback, useEffect, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  StyleSheet,
  RefreshControl,
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { BotInfo, ChatSession } from "../../api/types";
import { formatTime } from "../runs/format";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { MonoText } from "../../components/MonoText";
import { Button } from "../../components/Button";

export function BotScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { transport } = useConnection();
  const router = useRouter();
  const params = useLocalSearchParams<{ id: string }>();
  const id = params.id;

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [bot, setBot] = useState<BotInfo | null>(null);
  const [sessions, setSessions] = useState<ChatSession[]>([]);

  const loadData = useCallback(async () => {
    if (!transport || !id) return;
    try {
      const [botRes, sessionsRes] = await Promise.all([
        transport.run(argv.botsShow(id)),
        transport.run(argv.chatSessionsList(50, id)),
      ]);

      if (!botRes.ok) {
        setError(botRes.error?.message || `Bot '${id}' not found`);
        return;
      }

      setBot(botRes.data as BotInfo);

      if (sessionsRes.ok && Array.isArray(sessionsRes.data)) {
        setSessions(sessionsRes.data as ChatSession[]);
      } else {
        setSessions([]);
      }

      setError(null);
    } catch (err: any) {
      setError(err?.message || `Failed to load bot '${id}'`);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport, id]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport || !id) return;
      await loadData();
    });
    return () => {
      mounted = false;
    };
  }, [transport, id, loadData]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadData();
  };

  const handleNewChat = () => {
    if (!bot || !bot.enabled) return;
    router.push({
      pathname: "/(tabs)/bots/[id]/chat",
      params: { id: bot.id },
    });
  };

  const handleMemory = () => {
    if (!bot) return;
    router.push({
      pathname: "/(tabs)/bots/[id]/memory",
      params: { id: bot.id },
    });
  };

  const handleSchedules = () => {
    if (!bot) return;
    router.push({
      pathname: "/(tabs)/bots/[id]/schedules",
      params: { id: bot.id },
    });
  };

  const handleOpenSession = (sessionId: string) => {
    if (!bot) return;
    router.push({
      pathname: "/(tabs)/bots/[id]/chat",
      params: { id: bot.id, session: sessionId },
    });
  };

  if (loading) {
    return <Loading title="Loading bot..." testID="bot-loading" />;
  }

  if (error || !bot) {
    return (
      <ErrorState
        message={error || `Bot '${id}' not found`}
        onRetry={loadData}
        testID="bot-error-state"
      />
    );
  }

  const isFather = bot.kind === "father" || bot.id === "father";
  const harnessText = bot.harness?.name
    ? bot.harness.model
      ? `${bot.harness.name} · ${bot.harness.model}`
      : bot.harness.name
    : "default harness";

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={[styles.content, { padding: spacing.md }]}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={handleRefresh}
          tintColor={colors.primary}
          colors={[colors.primary]}
        />
      }
      testID="bot-detail-scroll"
    >
      {/* Bot Info Card */}
      <Card testID="bot-info-card">
        <View style={styles.headerRow}>
          <Text
            style={[
              typography.title,
              { color: colors.text, fontWeight: "700", flexShrink: 1 },
            ]}
            numberOfLines={1}
            testID="bot-name"
          >
            {bot.name}
          </Text>
          <View style={styles.badgeRow}>
            {isFather ? (
              <Badge label="Chief of staff" color="amber" testID="badge-father" />
            ) : null}
            {bot.is_head ? (
              <Badge label="Head" color="amber" testID="badge-head" />
            ) : null}
            {!bot.enabled ? (
              <Badge label="Disabled" color="neutral" testID="badge-disabled" />
            ) : null}
          </View>
        </View>

        <MonoText
          style={{ color: colors.textSecondary, marginTop: 4 }}
          testID="bot-id"
        >
          {bot.id}
        </MonoText>

        {bot.description ? (
          <Text
            style={[
              typography.body,
              { color: colors.text, marginTop: spacing.sm },
            ]}
            testID="bot-description"
          >
            {bot.description}
          </Text>
        ) : null}

        <View style={[styles.metaGrid, { marginTop: spacing.md }]}>
          <View style={styles.metaItem}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              Department
            </Text>
            <Text
              style={[
                typography.body,
                { color: colors.text, fontWeight: "600", marginTop: 2 },
              ]}
              testID="bot-department"
            >
              {bot.department || "No department"}
            </Text>
          </View>

          <View style={styles.metaItem}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              Harness & Model
            </Text>
            <Text
              style={[
                typography.body,
                { color: colors.text, fontWeight: "600", marginTop: 2 },
              ]}
              testID="bot-harness"
            >
              {harnessText}
            </Text>
          </View>
        </View>

        {/* Action Buttons: New Chat, Memory and Schedules */}
        <View style={[styles.actionButtons, { marginTop: spacing.lg }]}>
          <View style={{ flex: 1, marginRight: spacing.sm }}>
            <Button
              title="New chat"
              onPress={handleNewChat}
              disabled={!bot.enabled}
              testID="new-chat-button"
            />
            {!bot.enabled ? (
              <Text
                style={[
                  typography.caption,
                  { color: colors.danger, marginTop: 4, textAlign: "center" },
                ]}
                testID="bot-disabled-notice"
              >
                This bot is disabled on the PC.
              </Text>
            ) : null}
          </View>

          <View style={{ flex: 1, marginHorizontal: spacing.xs }}>
            <Button
              title="Memory"
              variant="secondary"
              onPress={handleMemory}
              testID="memory-button"
            />
          </View>

          <View style={{ flex: 1, marginLeft: spacing.sm }}>
            <Button
              title="Schedules"
              variant="secondary"
              onPress={handleSchedules}
              testID="schedules-button"
            />
          </View>
        </View>
      </Card>

      {/* Bot Chat Sessions */}
      <View style={[styles.sessionsSection, { marginTop: spacing.lg }]}>
        <Text
          style={[
            typography.heading,
            { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
          ]}
        >
          Chat Sessions
        </Text>

        {sessions.length === 0 ? (
          <Card testID="no-sessions-card">
            <Text
              style={[
                typography.body,
                { color: colors.textSecondary, textAlign: "center" },
              ]}
            >
              No chat sessions with this bot yet.
            </Text>
          </Card>
        ) : (
          sessions.map((sess) => (
            <TouchableOpacity
              key={sess.id}
              onPress={() => handleOpenSession(sess.id)}
              accessibilityRole="button"
              accessibilityLabel={`Session: ${sess.title}`}
              testID={`session-row-${sess.id}`}
              style={{ minHeight: minTouchTarget }}
            >
              <Card style={styles.sessionCard}>
                <View style={styles.sessionHeader}>
                  <Text
                    style={[
                      typography.body,
                      { color: colors.text, fontWeight: "600", flexShrink: 1 },
                    ]}
                    numberOfLines={1}
                  >
                    {sess.title}
                  </Text>
                  <View
                    style={{
                      flexDirection: "row",
                      alignItems: "center",
                      marginLeft: spacing.sm,
                    }}
                  >
                    {sess.schedule_id ? (
                      <Badge
                        label="Scheduled"
                        color="amber"
                        testID={`badge-scheduled-${sess.id}`}
                      />
                    ) : null}
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary, marginLeft: spacing.xs },
                      ]}
                    >
                      {sess.message_count} msg
                    </Text>
                  </View>
                </View>
                <View style={[styles.sessionFooter, { marginTop: 4 }]}>
                  <Text style={[typography.caption, { color: colors.textSecondary }]}>
                    {formatTime(sess.updated_at)}
                  </Text>
                  <Text style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}>
                    Open ›
                  </Text>
                </View>
              </Card>
            </TouchableOpacity>
          ))
        )}
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    paddingBottom: 40,
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  metaGrid: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  metaItem: {
    flex: 1,
  },
  actionButtons: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  sessionsSection: {
    marginTop: 16,
  },
  sessionCard: {
    marginVertical: 4,
  },
  sessionHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  sessionFooter: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});

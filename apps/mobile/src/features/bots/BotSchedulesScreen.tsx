import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Text,
  ScrollView,
  RefreshControl,
  StyleSheet,
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { SchedulesList } from "../../api/types";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Card } from "../../components/Card";
import { ScheduleRow } from "./ScheduleRow";

export function BotSchedulesScreen() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();
  const params = useLocalSearchParams<{ id: string }>();
  const id = params.id;

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [list, setList] = useState<SchedulesList | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const loadData = useCallback(async () => {
    if (!transport || !id) return;
    try {
      const res = await transport.run(argv.schedulesList(id));
      if (!res.ok) {
        setError(res.error?.message || tRef.current.bots.schedulesNotFound(id));
        return;
      }
      setList(res.data as SchedulesList);
      setError(null);
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : tRef.current.bots.failedToLoadSchedulesOfBot(id)
      );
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

  const handleOpen = (scheduleId: string) => {
    router.push({
      pathname: "/(tabs)/bots/[id]/schedule/[sid]",
      params: { id, sid: scheduleId },
    });
  };

  if (loading) {
    return <Loading title={t.bots.loadingSchedules} testID="bot-schedules-loading" />;
  }

  if (error || !list) {
    return (
      <ErrorState
        message={error || t.bots.schedulesNotFound(id)}
        onRetry={loadData}
        testID="bot-schedules-error-state"
      />
    );
  }

  const showPausedBanner = !list.scheduler.enabled;
  const showNoSchedulerBanner = list.scheduler.enabled && !list.scheduler.running;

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
      testID="bot-schedules-list"
    >
      {showPausedBanner ? (
        <Card
          testID="scheduler-banner"
          style={{
            backgroundColor: colors.warningBg,
            borderColor: colors.warning,
          }}
        >
          <Text style={[typography.body, { color: colors.text }]}>
            {t.bots.allSchedulesPaused}
          </Text>
        </Card>
      ) : null}

      {showNoSchedulerBanner ? (
        <Card
          testID="scheduler-banner"
          style={{
            backgroundColor: colors.warningBg,
            borderColor: colors.warning,
          }}
        >
          <Text style={[typography.body, { color: colors.text }]}>
            {t.bots.noSchedulerRunning}
          </Text>
        </Card>
      ) : null}

      {list.items.length === 0 ? (
        <Card testID="bot-schedules-empty">
          <Text
            style={[
              typography.body,
              { color: colors.textSecondary, textAlign: "center" },
            ]}
          >
            {t.bots.noSchedulesForBot}
          </Text>
        </Card>
      ) : (
        list.items.map((schedule) => (
          <ScheduleRow
            key={schedule.id}
            schedule={schedule}
            onPress={() => handleOpen(schedule.id)}
          />
        ))
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    paddingBottom: 32,
  },
});

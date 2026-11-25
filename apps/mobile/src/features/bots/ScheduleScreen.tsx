import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  Alert,
  StyleSheet,
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type {
  RunInfo,
  ScheduleDetail,
  ScheduleState,
  SchedulesRuns,
} from "../../api/types";
import type { StreamHandle } from "../../api/transport";
import { RemoteError } from "../../api/errors";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { MonoText } from "../../components/MonoText";
import {
  formatDuration,
  localTime,
  runStatusColor,
  runStatusLabel,
  statusColor,
  statusLabel,
} from "./schedules";

export function ScheduleScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();
  const params = useLocalSearchParams<{ id: string; sid: string }>();
  const id = params.id;
  const sid = params.sid;

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [schedule, setSchedule] = useState<ScheduleDetail | null>(null);
  const [runs, setRuns] = useState<RunInfo[]>([]);

  const [actionPending, setActionPending] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const streamRef = useRef<StreamHandle | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const loadData = useCallback(async () => {
    if (!transport || !id || !sid) return;
    try {
      const [showRes, runsRes] = await Promise.all([
        transport.run(argv.scheduleShow(id, sid)),
        transport.run(argv.scheduleRuns(id, sid)),
      ]);

      if (!showRes.ok) {
        setError(showRes.error?.message || tRef.current.bots.scheduleNotFound(sid, id));
        return;
      }

      setSchedule(showRes.data as ScheduleDetail);

      if (runsRes.ok) {
        const data = runsRes.data as SchedulesRuns;
        setRuns(Array.isArray(data.items) ? data.items : []);
      } else {
        setRuns([]);
      }

      setError(null);
    } catch (err: unknown) {
      setError(
        err instanceof Error
          ? err.message
          : tRef.current.bots.failedToLoadScheduleOfBot(sid, id)
      );
    } finally {
      setLoading(false);
    }
  }, [transport, id, sid]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport || !id || !sid) return;
      await loadData();
    });
    return () => {
      mounted = false;
    };
  }, [transport, id, sid, loadData]);

  useEffect(() => {
    return () => {
      if (streamRef.current) {
        void streamRef.current.cancel();
      }
    };
  }, [transport, id, sid]);

  const handleToggle = async () => {
    if (!transport || !schedule || actionPending) return;
    setActionPending(true);
    setActionError(null);
    try {
      const res = await transport.run(
        schedule.enabled ? argv.schedulePause(id, sid) : argv.scheduleResume(id, sid)
      );
      if (res.ok) {
        const data = res.data as ScheduleState;
        if (data.scope === "one" && data.schedule) {
          setSchedule(data.schedule);
        } else {
          await loadData();
        }
      } else {
        setActionError(res.error?.message || tRef.current.bots.requestFailed);
      }
    } catch (err: unknown) {
      setActionError(
        err instanceof Error ? err.message : tRef.current.bots.requestFailed
      );
    } finally {
      setActionPending(false);
    }
  };

  const startRun = async () => {
    if (!transport || !schedule || running) return;
    setRunError(null);
    setRunning(true);

    const handle = transport.stream(argv.scheduleRun(id, sid), () => {});
    streamRef.current = handle;

    try {
      const envelope = await handle.done;
      if (!envelope.ok) {
        setRunError(envelope.error?.message || tRef.current.bots.runDidNotStart);
      }
    } catch (err: unknown) {
      if (!(err instanceof RemoteError && err.kind === "ABORTED")) {
        setRunError(err instanceof Error ? err.message : tRef.current.bots.runFailed);
      }
    } finally {
      streamRef.current = null;
      setRunning(false);
      await loadData();
    }
  };

  const handleRunNow = () => {
    if (!schedule || running) return;
    Alert.alert(t.bots.runNowConfirm(schedule.name), undefined, [
      { text: t.common.cancel, style: "cancel" },
      {
        text: t.common.run,
        onPress: () => {
          void startRun();
        },
      },
    ]);
  };

  const handleStop = async () => {
    if (streamRef.current) {
      await streamRef.current.cancel();
    }
  };

  const handleOpenRun = (run: RunInfo) => {
    if (!run.session_id) return;
    router.push({
      pathname: "/(tabs)/bots/[id]/chat",
      params: { id, session: run.session_id },
    });
  };

  if (loading) {
    return <Loading title={t.bots.loadingSchedule} testID="schedule-loading" />;
  }

  if (error || !schedule) {
    return (
      <ErrorState
        message={error || t.bots.scheduleNotFound(sid, id)}
        onRetry={loadData}
        testID="schedule-error-state"
      />
    );
  }

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={[styles.content, { padding: spacing.md }]}
      testID="schedule-detail"
    >
      <Card>
        <View style={styles.headerRow}>
          <Text
            style={[
              typography.title,
              { color: colors.text, fontWeight: "700", flexShrink: 1 },
            ]}
            numberOfLines={2}
            testID="schedule-name"
          >
            {schedule.name}
          </Text>
          <Badge
            label={statusLabel(schedule.status, t)}
            color={statusColor(schedule.status)}
            testID="schedule-status"
          />
        </View>

        <Text
          style={[
            typography.body,
            { color: colors.textSecondary, marginTop: spacing.xs },
          ]}
          testID="schedule-trigger"
        >
          {schedule.trigger_text}
        </Text>

        <Text
          style={[typography.body, { color: colors.text, marginTop: spacing.sm }]}
          testID="schedule-next-run"
        >
          {schedule.next_run_at
            ? t.bots.nextRunPrefix(localTime(schedule.next_run_at))
            : t.bots.notScheduled}
        </Text>
      </Card>

      <Card>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, fontWeight: "600" },
          ]}
        >
          {t.bots.prompt}
        </Text>
        <MonoText
          style={{ color: colors.text, marginTop: spacing.xs }}
          testID="schedule-prompt"
        >
          {schedule.prompt}
        </MonoText>
      </Card>

      <View style={[styles.actionRow, { marginTop: spacing.sm }]}>
        <View style={{ flex: 1, marginRight: spacing.sm }}>
          <Button
            title={schedule.enabled ? t.common.pause : t.common.resume}
            variant="secondary"
            onPress={handleToggle}
            disabled={actionPending}
            testID={schedule.enabled ? "pause-button" : "resume-button"}
          />
        </View>
        <View style={{ flex: 1, marginLeft: spacing.sm }}>
          <Button
            title={t.bots.runNow}
            onPress={handleRunNow}
            disabled={running || actionPending}
            testID="run-now-button"
          />
        </View>
      </View>

      {actionError ? (
        <Text
          style={[
            typography.body,
            { color: colors.danger, marginTop: spacing.sm },
          ]}
          testID="schedule-action-error"
        >
          {actionError}
        </Text>
      ) : null}

      {running ? (
        <Card
          testID="schedule-running"
          style={{ backgroundColor: colors.warningBg, borderColor: colors.warning }}
        >
          <Text
            style={[typography.body, { color: colors.text, fontWeight: "600" }]}
          >
            {t.bots.runningNotice}
          </Text>
          <View style={{ marginTop: spacing.sm }}>
            <Button
              title={t.common.stop}
              variant="danger"
              onPress={handleStop}
              testID="stop-run-button"
            />
          </View>
        </Card>
      ) : null}

      {runError ? (
        <Text
          style={[
            typography.body,
            { color: colors.danger, marginTop: spacing.sm },
          ]}
          testID="schedule-run-error"
        >
          {runError}
        </Text>
      ) : null}

      <Text
        style={[
          typography.heading,
          {
            color: colors.text,
            fontWeight: "700",
            marginTop: spacing.lg,
            marginBottom: spacing.sm,
          },
        ]}
      >
        {t.bots.runsHeader}
      </Text>

      {runs.length === 0 ? (
        <Card testID="schedule-runs-empty">
          <Text
            style={[
              typography.body,
              { color: colors.textSecondary, textAlign: "center" },
            ]}
          >
            {t.bots.noRunsYet}
          </Text>
        </Card>
      ) : (
        runs.map((run) => (
          <TouchableOpacity
            key={run.run_id}
            onPress={() => handleOpenRun(run)}
            disabled={!run.session_id}
            accessibilityRole={run.session_id ? "button" : undefined}
            accessibilityLabel={`Run ${run.run_id}`}
            testID={`run-row-${run.run_id}`}
            style={{ minHeight: minTouchTarget }}
          >
            <Card>
              <View style={styles.headerRow}>
                <Badge
                  label={runStatusLabel(run.status, t)}
                  color={runStatusColor(run.status)}
                  testID={`run-status-${run.run_id}`}
                />
                <Text
                  style={[
                    typography.caption,
                    { color: colors.textSecondary, marginLeft: spacing.sm },
                  ]}
                  testID={`run-started-${run.run_id}`}
                >
                  {localTime(run.started_at)}
                </Text>
              </View>
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary, marginTop: spacing.xs },
                ]}
                testID={`run-duration-${run.run_id}`}
              >
                {formatDuration(run.duration_ms)}
              </Text>
              {run.error ? (
                <Text
                  style={[
                    typography.caption,
                    { color: colors.danger, marginTop: spacing.xs },
                  ]}
                  testID={`run-error-${run.run_id}`}
                >
                  {run.error.message}
                </Text>
              ) : null}
            </Card>
          </TouchableOpacity>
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
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  actionRow: {
    flexDirection: "row",
    alignItems: "center",
  },
});

import type { ScheduleView } from "../../api/bots";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  Dialog,
  Dot,
  GroupCard,
  GroupList,
  Notice,
  Parts,
  RowSwitch,
  Screen,
  Section,
  Skeleton,
  Stack,
  Text,
  WideButton,
  type DotTone,
} from "../../design/primitives";
import { shortAgo } from "../chat/format";
import { useNow } from "../shared/clock";
import { RUN_LABEL, RUN_TONE, STATUS_LABEL, durationText, harnessText, lastRunText, misfireText, nextText, problemText, triggerKindText, utcText } from "./format";

// One schedule on the phone and tablet (Spec 32 section 12.4): its settings, its next runs, its task and its latest
// runs, each with the chat it opened. A command schedule shows its command in place of the task, and each of its runs the
// exit code; its log is read on the PC. A switch pauses and resumes it with no question; Run now asks first.

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info" };

export interface ScheduleDetailUi {
  /** The question of Run now is open. */
  asking: boolean;
  /** Run now is running on the PC. */
  running: boolean;
  /** An answer that refused, verbatim. */
  refusal: string | null;
}

export const initialScheduleUi: ScheduleDetailUi = { asking: false, running: false, refusal: null };

export interface ScheduleDetailViewProps {
  state: ScreenState<ScheduleView>;
  ui: ScheduleDetailUi;
  onBack?: (() => void) | undefined;
  onRetry: () => void;
  /** Resolves when the PC has answered: the switch shows its ring until then. */
  onToggle: (on: boolean) => Promise<unknown>;
  onAskRun: () => void;
  onRun: () => void;
  onCancel: () => void;
  onDismiss: () => void;
  onOpenSession: (id: string) => void;
}

export function ScheduleDetailView(props: ScheduleDetailViewProps) {
  const { state, ui } = props;
  const now = useNow();
  const view = state.data;
  const back = props.onBack ? { label: "Schedules", onPress: props.onBack } : undefined;
  if (state.status === "loading") {
    return (
      <Screen title="Schedule" large back={back}>
        <Skeleton label="Loading the schedule" slow={state.slow} shape="detail" />
      </Screen>
    );
  }
  if (view === null) {
    return (
      <Screen title="Schedule" large back={back}>
        <Notice tone="danger" title="The schedule did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const { detail, runs, bot } = view;
  const command = detail.kind === "command" ? (detail.command ?? "") : null;
  return (
    <>
      <Screen
        title={detail.name}
        subtitle={`${bot.name} · ${detail.trigger_text}`}
        large
        back={back}
        status={{ tone: detail.status === "active" ? "success" : detail.status === "done" || detail.status === "bot-disabled" ? "muted" : "warning", label: STATUS_LABEL[detail.status] }}
      >
        <WideButton icon="zap" label="Run now" context={detail.name} disabled={ui.running || detail.status === "bot-disabled"} onPress={props.onAskRun} />
        {ui.running ? <Badge label="Running" tone="info" dot announce /> : null}
        {ui.refusal ? (
          <Notice tone="danger" title="The PC refused" action={{ label: "Dismiss", onPress: props.onDismiss }}>
            {ui.refusal}
          </Notice>
        ) : null}
        {state.stale && state.error ? (
          <Notice tone="warning" title="The schedule could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error.message}
          </Notice>
        ) : null}
        <Stack gap={4}>
          <Section label="Settings">
            <GroupList
              label="Settings"
              rows={[
                {
                  id: "on",
                  title: "On",
                  action: (
                    <RowSwitch label={`${detail.name} is on`} checked={detail.enabled && detail.status !== "done"} disabled={detail.status === "done"} onChange={props.onToggle} />
                  ),
                },
                { id: "when", title: "When", value: detail.trigger_text },
                { id: "next", title: "Next run", value: detail.status === "paused" ? "Paused" : nextText(detail) },
                { id: "last", title: "Last run", value: lastRunText(detail.last_run) },
                { id: "kind", title: "What runs", value: command === null ? "Agent task" : "Command" },
                ...(command === null ? [{ id: "answers", title: "Answers with", value: harnessText(detail) }] : []),
                { id: "misfire", title: "If missed", value: misfireText(detail) },
                // A command stops at its own time limit, set when it was registered; the phone does not read it.
                ...(command === null ? [{ id: "timeout", title: "Stops after", value: `${detail.timeout_minutes} min` }] : []),
              ]}
            />
          </Section>
          <Section label="Next runs" count={detail.next_runs.length}>
            {detail.next_runs.length === 0 ? (
              <GroupCard>
                <Text tone="muted">None: the schedule will not fire.</Text>
              </GroupCard>
            ) : (
              <GroupList label="Next runs" rows={detail.next_runs.map((at) => ({ id: at, title: utcText(at) }))} />
            )}
          </Section>
          <Section label={command === null ? "Task" : "Command"}>
            <GroupCard>{command === null ? <Text>{detail.prompt ?? ""}</Text> : <Text variant="mono">{command}</Text>}</GroupCard>
          </Section>
          <Section label="Last runs" count={runs.length}>
            {runs.length === 0 ? (
              <GroupCard>
                <Text tone="muted">Never run.</Text>
              </GroupCard>
            ) : (
              <GroupList
                label="Last runs"
                rows={runs.map((run) => {
                  const session = run.session_id;
                  const exit = run.kind === "command" && typeof run.exit_code === "number" ? `Exit ${run.exit_code}` : null;
                  return {
                    id: run.run_id,
                    lead: <Dot bare tone={TONE[RUN_TONE[run.status]] ?? "muted"} label={RUN_LABEL[run.status]} />,
                    title: utcText(run.started_at),
                    second: <Parts items={[RUN_LABEL[run.status], exit, triggerKindText(run), durationText(run)]} />,
                    meta: problemText(run) ?? undefined,
                    time: shortAgo(run.started_at, now),
                    onPress: session ? () => props.onOpenSession(session) : undefined,
                    openLabel: session ? "Open its chat" : undefined,
                  };
                })}
              />
            )}
          </Section>
        </Stack>
        <Text size="sm" tone="muted">
          Add, edit and delete schedules on the PC.
        </Text>
      </Screen>
      {ui.asking ? (
        <Dialog
          title={`Run ${detail.name} now?`}
          icon="zap"
          onClose={props.onCancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={props.onCancel} />
              <Button icon="zap" label="Run" onPress={props.onRun} />
            </>
          }
        >
          <Text>
            {command === null ? `It opens a new chat with ${bot.name} and runs the task now, as well as at its times.` : `It runs ${command} now, as well as at its times.`}
          </Text>
        </Dialog>
      ) : null}
    </>
  );
}


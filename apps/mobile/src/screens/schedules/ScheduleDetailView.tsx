import type { RunInfo, ScheduleInfo } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import {
  Button,
  Dialog,
  Dot,
  GroupCard,
  GroupList,
  Notice,
  Parts,
  RowSwitch,
  RunLegend,
  RunTimeline,
  Screen,
  Section,
  Segmented,
  Skeleton,
  Stack,
  Text,
  WideButton,
  type DotTone,
  type GroupRow,
} from "../../design/primitives";
import { shortAgo } from "../chat/format";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount } from "../shared/format";
import { canSwitch, isCommand, isOn } from "./appSchedules";
import type { SchedulePage } from "./client";
import { RUN_LABEL, RUN_TONE, STATUS_LABEL, durationText, harnessText, lastRunText, misfireText, nextText, problemText, triggerKindText, utcText } from "./format";
import { RANGES, timelineOf, type RunRange } from "./timeline";

// One schedule of the phone and the tablet (Spec 32 section 12.4): its runs first, on a timeline and as rows, each with the
// chat it opened; then its settings, its next runs and its task. The switch turns it on and off with no question, Run now
// asks first. A command schedule is only read here: no switch, no Run now, and its log stays on the computer.

/** Runs shown first, and added by "Show more". */
const RUN_ROWS = 20;

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info" };

export interface ScheduleDetailUi {
  /** The question of Run now is open. */
  asking: boolean;
  /** Run now is running on the computer. */
  running: boolean;
  /** The switch waits for its answer, at its new side. */
  switching: boolean | null;
  /** Why the switch or Run now did not do it; `open`: nobody knows whether it did. */
  failure: { title: string; text: string; open: boolean } | null;
  range: RunRange;
  /** How many times "Show more" was pressed. */
  pages: number;
}

export const initialScheduleUi: ScheduleDetailUi = { asking: false, running: false, switching: null, failure: null, range: "7d", pages: 0 };

export interface ScheduleDetailViewProps {
  state: ScreenState<SchedulePage>;
  ui: ScheduleDetailUi;
  /** Left out beside the list. */
  onBack?: (() => void) | undefined;
  onRetry: () => void;
  onUi: (part: Partial<ScheduleDetailUi>) => void;
  /** Resolves when the computer has answered: the switch takes no second press until then. */
  onToggle: (on: boolean) => unknown;
  onRun: () => unknown;
  onStop: () => void;
  onOpenChat: (session: string) => void;
}

function runRow(run: RunInfo, now: Date, onOpenChat: ScheduleDetailViewProps["onOpenChat"]): GroupRow {
  const session = run.session_id;
  const exit = run.kind === "command" && typeof run.exit_code === "number" ? `Exit ${run.exit_code}` : null;
  return {
    id: run.run_id,
    lead: <Dot bare tone={TONE[RUN_TONE[run.status]] ?? "muted"} label={RUN_LABEL[run.status]} />,
    title: utcText(run.started_at),
    second: <Parts items={[RUN_LABEL[run.status], exit, triggerKindText(run), durationText(run)]} />,
    meta: problemText(run) ?? undefined,
    time: shortAgo(run.started_at, now),
    onPress: session ? () => onOpenChat(session) : undefined,
    openLabel: session ? "Open its chat" : undefined,
  };
}

function History({ page, props }: { page: SchedulePage; props: ScheduleDetailViewProps }) {
  const now = useNow();
  const { ui } = props;
  const { detail, runs } = page;
  if (runs === null) {
    return (
      <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        The computer did not answer.
      </Notice>
    );
  }
  if (runs.length === 0) {
    return (
      <GroupCard>
        <Text tone="muted">It has not run yet.</Text>
      </GroupCard>
    );
  }
  const line = timelineOf(detail, runs, ui.range, now);
  const shown = runs.slice(0, RUN_ROWS * (ui.pages + 1));
  return (
    <Stack gap={3}>
      <Segmented label="Range" value={ui.range} options={RANGES} onChange={(range) => props.onUi({ range: range as RunRange })} />
      <RunTimeline label="Its runs on a timeline" rows={[line.row]} ticks={line.ticks} now={line.now} />
      <RunLegend states={["ok", "running", "failed", "timeout", "skipped", "upcoming"]} />
      <Text size="xs" tone="muted">Times are UTC.</Text>
      <GroupList label="Runs" rows={shown.map((run) => runRow(run, now, props.onOpenChat))} />
      {runs.length > shown.length ? (
        <Stack gap={2} align="center">
          <Text size="sm" tone="muted" announce>{`Showing ${formatCount(shown.length)} of ${formatCount(runs.length)} runs`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(RUN_ROWS, runs.length - shown.length)} more`} onPress={() => props.onUi({ pages: ui.pages + 1 })} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function settingsOf(detail: SchedulePage["detail"]): GroupRow[] {
  const command = isCommand(detail);
  return [
    { id: "agent", title: "Agent", value: own(detail.bot_name) },
    { id: "kind", title: "What runs", value: command ? "Command" : "Agent task" },
    { id: "when", title: "When", value: detail.trigger_text },
    { id: "next", title: "Next run", value: nextText(detail) },
    { id: "last", title: "Last run", value: lastRunText(detail.last_run) },
    ...(command ? [] : [{ id: "chat", title: "Chat", value: "A new one each run" }, { id: "answers", title: "Answers with", value: harnessText(detail) }]),
    { id: "misfire", title: "If missed", value: misfireText(detail) },
    // A command stops at its own time limit, set when it was registered; the app does not read it.
    ...(command ? [] : [{ id: "timeout", title: "Stops after", value: `${formatCount(detail.timeout_minutes)} min` }]),
  ];
}

const statusTone = ({ status }: Pick<ScheduleInfo, "status">): DotTone => (status === "active" ? "success" : status === "done" || status === "paused" ? "muted" : "warning");

export function ScheduleDetailView(props: ScheduleDetailViewProps) {
  const { state, ui } = props;
  const now = useNow();
  const page = state.data;
  const back = props.onBack ? { label: "Schedules", onPress: props.onBack } : undefined;
  if (page === null) {
    return (
      <Screen title="Schedule" large back={back}>
        {state.status === "error" ? (
          <Notice tone="danger" title="The schedule did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The computer did not answer."}
          </Notice>
        ) : (
          <Skeleton label="Loading the schedule" slow={state.slow} shape="detail" />
        )}
      </Screen>
    );
  }
  const { detail } = page;
  const command = isCommand(detail);
  const cancel = () => props.onUi({ asking: false });
  return (
    <>
      <Screen
        title={own(detail.name)}
        subtitle={`${own(detail.bot_name)} · ${detail.trigger_text}`}
        large
        back={back}
        status={{ tone: statusTone(detail), label: STATUS_LABEL[detail.status] }}
      >
        <Stack gap={4}>
          {state.stale && state.error ? (
            <Notice tone="warning" title="The schedule could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
              {`${state.error.message} Showing it from ${formatAgo(state.fetched_at, now)}.`}
            </Notice>
          ) : null}
          {detail.status === "bot-disabled" ? (
            <Notice tone="warning" title={`${own(detail.bot_name)} is off`}>
              Its schedules do not fire until the agent is turned on.
            </Notice>
          ) : null}
          {ui.failure ? (
            <Notice tone={ui.failure.open ? "warning" : "danger"} title={ui.failure.title} action={{ label: "Dismiss", onPress: () => props.onUi({ failure: null }) }}>
              {ui.failure.text}
            </Notice>
          ) : null}
          {ui.running ? (
            <Notice tone="info" title="Running now" action={{ label: "Stop", onPress: props.onStop }}>
              Keep this page open until the run finishes; leaving stops it.
            </Notice>
          ) : null}
          {command ? null : (
            <>
              <WideButton icon="zap" label="Run now" context={own(detail.name)} disabled={ui.running || detail.status === "bot-disabled"} onPress={() => props.onUi({ asking: true })} />
              {canSwitch(detail) ? (
                <GroupList label="On" rows={[{ id: "on", title: "On", action: <RowSwitch label={`${own(detail.name)} is on`} checked={ui.switching ?? isOn(detail)} onChange={props.onToggle} /> }]} />
              ) : null}
            </>
          )}
          <Section label="Runs">
            <History page={page} props={props} />
          </Section>
          <Section label="Settings">
            <GroupList label="Settings" rows={settingsOf(detail)} />
          </Section>
          {detail.next_runs.length > 0 && detail.next_run_at ? (
            <Section label="Next runs">
              <GroupList label="Next runs" rows={detail.next_runs.map((at) => ({ id: at, title: utcText(at) }))} />
            </Section>
          ) : null}
          <Section label={command ? "Command" : "Task"}>
            <GroupCard>
              <Text>{own((command ? detail.command : detail.prompt) ?? "")}</Text>
            </GroupCard>
          </Section>
          <Text size="sm" tone="muted">{command ? "This one runs a command: turn it on or off, run it and change it on the PC." : "Change or delete it on the PC."}</Text>
        </Stack>
      </Screen>
      {ui.asking ? (
        <Dialog
          title={`Run ${own(detail.name)} now?`}
          icon="zap"
          onClose={cancel}
          actions={
            <>
              <Button variant="ghost" label="Cancel" onPress={cancel} />
              <Button icon="zap" label="Run" onPress={props.onRun} />
            </>
          }
        >
          <Text>{`It opens a new chat with ${own(detail.bot_name)} and runs the task now, as well as at its times.`}</Text>
        </Dialog>
      ) : null}
    </>
  );
}

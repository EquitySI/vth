import type { BotView } from "../../design/contract/bots";
import { Button, Dot, GroupCard, GroupList, Notice, Parts, ProgressBar, Section, Skeleton, Stack, Text, type DotTone } from "../../design/primitives";
import { agoText, shortAgo } from "../chat/format";
import { RUN_LABEL, RUN_TONE, problemText, triggerKindText, utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { formatCount, plural } from "../shared/format";
import type { ScreenState } from "../../design/contract/common";
import type { RunsBoard } from "../../design/contract/schedules";
import { PAGE, sessionsOf, type BotDetailUi } from "./botDetail";
import { bytesText, harnessLine, memoryUsage } from "./format";

// A bot on the phone and tablet, read only: its chats, the runs of its schedules, who it is and what it holds, as
// grouped lists in the PC's reading order. Its harness and model are text: the phone picks neither.

const RECENT_RUNS = 10;
const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info" };

export interface OverviewProps {
  bot: BotView;
  ui: BotDetailUi;
  onOpenSession: (id: string) => void;
  onMore: () => void;
}

export interface ScheduleRunsProps {
  /** The runs of the bot's schedules over the last 7 days. */
  runs: ScreenState<RunsBoard>;
  /** Open the Runs view of this bot. */
  onAllRuns: () => void;
  /** Load the runs again. */
  onRetry: () => void;
}

function Chats({ bot, ui, onOpenSession, onMore }: OverviewProps) {
  const now = useNow();
  const sessions = sessionsOf(bot.sessions);
  const shown = sessions.slice(0, ui.limits.sessions);
  const more = sessions.length - shown.length;
  return (
    <Section label="Chats" count={sessions.length}>
      {sessions.length === 0 ? (
        <GroupCard>
          <Text tone="muted">No chat yet. Its Home chat starts when you first talk to it.</Text>
        </GroupCard>
      ) : (
        <Stack gap={3}>
          <GroupList
            label="Chats"
            rows={shown.map((session) => ({
              id: session.id,
              title: session.title,
              second: plural(session.message_count, "message"),
              meta: session.home ? "Home · always kept · renew only" : session.schedule_id ? "Scheduled" : undefined,
              time: shortAgo(session.updated_at, now),
              onPress: () => onOpenSession(session.id),
              openLabel: "Open this chat",
            }))}
          />
          {more > 0 ? (
            <Stack gap={2}>
              <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(sessions.length)} chats`}</Text>
              <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={onMore} />
            </Stack>
          ) : null}
        </Stack>
      )}
    </Section>
  );
}

function Runs({ runs, onOpenSession, onAllRuns, onRetry }: ScheduleRunsProps & Pick<OverviewProps, "onOpenSession">) {
  const now = useNow();
  const rows = runs.data?.runs.filter((run) => run.session_id !== null).slice(0, RECENT_RUNS) ?? [];
  return (
    <Section label="Schedule runs" link={{ label: "See all", context: "runs and schedules", onPress: onAllRuns }}>
      {runs.status === "loading" ? (
        <GroupCard>
          <Skeleton label="Loading the schedule runs" rows={3} slow={runs.slow} />
        </GroupCard>
      ) : runs.data === null ? (
        <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: onRetry }}>
          {runs.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : rows.length === 0 ? (
        <GroupCard>
          <Text tone="muted">{runs.data.schedules.length === 0 ? "This bot has no schedule." : "No run in the last 7 days."}</Text>
        </GroupCard>
      ) : (
        <GroupList
          label="Schedule runs"
          rows={rows.map((run) => {
            const session = run.session_id;
            const problem = problemText(run);
            return {
              id: run.run_id,
              lead: <Dot bare tone={TONE[RUN_TONE[run.status]] ?? "muted"} label={RUN_LABEL[run.status]} />,
              title: run.schedule_name,
              second: <Parts items={[RUN_LABEL[run.status], triggerKindText(run)]} />,
              meta: problem || utcText(run.started_at),
              time: run.started_at ? shortAgo(run.started_at, now) : undefined,
              onPress: session ? () => onOpenSession(session) : undefined,
              openLabel: session ? "Open its chat" : undefined,
            };
          })}
        />
      )}
    </Section>
  );
}

function About({ bot }: { bot: BotView["bot"] }) {
  return (
    <Section label="About">
      <Stack gap={3}>
        <GroupCard>
          <Text>{bot.description}</Text>
        </GroupCard>
        <GroupList
          label="About"
          rows={[
            { id: "department", title: "Department", value: bot.department_name ?? "None" },
            { id: "role", title: "Role", value: bot.kind === "father" ? "Chief of staff" : bot.is_head ? "Head of its department" : "Member" },
            { id: "harness", title: "Answers with", value: harnessLine(bot.harness) },
            { id: "template", title: "Template", value: bot.template ?? "None" },
          ]}
        />
      </Stack>
    </Section>
  );
}

function Usage({ bot }: { bot: BotView }) {
  const usage = memoryUsage(bot.stats.memory_bytes);
  return (
    <Section label="Memory and files">
      <Stack gap={3}>
        <GroupList
          label="Memory and files"
          rows={[
            { id: "skills", title: "Own skills", value: formatCount(bot.stats.skills) },
            { id: "memory", title: "Memory files", value: formatCount(bot.stats.memory_files) },
            { id: "files", title: "Files", value: formatCount(bot.stats.files) },
          ]}
        />
        <GroupCard>
          <Text weight="medium">Memory</Text>
          <ProgressBar label="Memory used" value={usage.value} tone={usage.tone} />
          <Text size="sm" tone="muted">
            {usage.text}
          </Text>
        </GroupCard>
        {bot.stats.over_limit ? (
          <Notice tone="warning" title="Memory is over its limit">
            {`The bot holds ${bytesText(bot.stats.memory_bytes)}; the most is ${bytesText(1_048_576)}. It cannot add notes until its memory is trimmed: ask it to, or edit the files.`}
          </Notice>
        ) : null}
      </Stack>
    </Section>
  );
}

export function AppBot(props: OverviewProps & ScheduleRunsProps & { onMoreMemory: () => void }) {
  const now = useNow();
  const files = props.bot.memory;
  const shown = files.slice(0, props.ui.limits.memory);
  const more = files.length - shown.length;
  return (
    <Stack gap={4}>
      <Chats {...props} />
      <Runs {...props} />
      <About bot={props.bot.bot} />
      <Usage bot={props.bot} />
      <Section label="Memory files" count={files.length}>
        <Stack gap={3}>
          <GroupList
            label="Memory files"
            rows={shown.map((file) => ({ id: file.name, title: file.name, mono: true, second: `${bytesText(file.bytes)} · ${agoText(file.updated_at, now)}` }))}
          />
          {more > 0 ? (
            <Stack gap={2}>
              <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(files.length)} memory files`}</Text>
              <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={props.onMoreMemory} />
            </Stack>
          ) : null}
        </Stack>
      </Section>
    </Stack>
  );
}

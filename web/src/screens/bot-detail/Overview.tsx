import type { BotSession, BotView } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import type { RunsBoard, SchedulesApi } from "../../design/contract/schedules";
import { MEMORY_LIMIT_BYTES } from "../../design/contract/bots";
import { Badge, Button, Card, Columns, KeyValue, Notice, ProgressBar, RowList, Stack, Text, type RowItem } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCount, plural } from "../shared/format";
import { PAGE, sessionsOf, type BotDetailUi } from "./botDetail";
import { bytesText, harnessLine, memoryUsage } from "./format";
import { agoText } from "../chat/format";
import { BotRuns } from "../schedules/BotRuns";

// What a bot is and what it has done (Spec 16 section 18.22): who it is, its chats, how full its memory is. The PC
// shows it as the first tab; the app stacks the same cards, read-only, and adds the memory files.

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

export function AboutCard({ bot }: { bot: BotView["bot"] }) {
  return (
    <Card title="About" headingLevel={2}>
      <Stack gap={3}>
        <Text>{bot.description}</Text>
        <KeyValue
          items={[
            { label: "Department", value: bot.department_name ?? "None" },
            { label: "Role", value: bot.kind === "father" ? "Chief of staff" : bot.is_head ? "Head of its department" : "Member" },
            { label: "Answers with", value: harnessLine(bot.harness) },
            { label: "Template", value: bot.template ?? "None" },
          ]}
        />
      </Stack>
    </Card>
  );
}

function sessionRow(session: BotSession, now: Date, onOpen: (id: string) => void): RowItem {
  return {
    id: session.id,
    primary: (
      <Text weight="medium" lines={2}>
        {session.title}
      </Text>
    ),
    secondary: `${plural(session.message_count, "message").replace(/(\d) /, "$1 ")} · ${agoText(session.updated_at, now)}`,
    trailing: (
      <>
        {session.home ? <Badge label="Home" quiet /> : null}
        {session.home ? (
          <Text size="sm" tone="muted">
            always kept · renew only
          </Text>
        ) : null}
        {session.schedule_id ? <Badge label="Scheduled" quiet /> : null}
      </>
    ),
    onPress: () => onOpen(session.id),
    openLabel: "Open this chat",
  };
}

export function ChatsCard({ bot, ui, onOpenSession, onMore }: OverviewProps) {
  const now = useNow();
  const sessions = sessionsOf(bot.sessions);
  const shown = sessions.slice(0, ui.limits.sessions);
  const more = sessions.length - shown.length;
  return (
    <Card title="Chats" headingLevel={2}>
      {sessions.length === 0 ? (
        <Text tone="muted">No chat yet. Its Home chat starts when you first talk to it.</Text>
      ) : (
        <Stack gap={3}>
          <RowList label="Chats" items={shown.map((session) => sessionRow(session, now, onOpenSession))} />
          {more > 0 ? (
            <Stack gap={2} align="start">
              <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(sessions.length)} chats`}</Text>
              <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={onMore} />
            </Stack>
          ) : null}
        </Stack>
      )}
    </Card>
  );
}

export function UsageCard({ bot }: { bot: BotView }) {
  const usage = memoryUsage(bot.stats.memory_bytes);
  return (
    <Card title="Memory and files" headingLevel={2}>
      <Stack gap={3}>
        <KeyValue
          columns={1}
          items={[
            { label: "Own skills", value: formatCount(bot.stats.skills) },
            { label: "Memory files", value: formatCount(bot.stats.memory_files) },
            { label: "Files", value: formatCount(bot.stats.files) },
          ]}
        />
        <Stack gap={1}>
          <Text weight="medium">Memory</Text>
          <ProgressBar label="Memory used" value={usage.value} tone={usage.tone} />
          <Text size="sm" tone="muted">
            {usage.text}
          </Text>
        </Stack>
        {bot.stats.over_limit ? (
          <Notice tone="warning" title="Memory is over its limit">
            {`The bot holds ${bytesText(bot.stats.memory_bytes)}; the most is ${bytesText(MEMORY_LIMIT_BYTES)}. It cannot add notes until its memory is trimmed: ask it to, or edit the files.`}
          </Notice>
        ) : null}
      </Stack>
    </Card>
  );
}

/** The PC's first tab: the chats beside the runs of its schedules, who the bot is and what it holds under them. */
export function Overview(props: OverviewProps & ScheduleRunsProps & { schedules: SchedulesApi; now: () => string }) {
  // The runs card loads and fails on its own (`BotRuns`, Spec 16 section 18.22).
  const runs = (
    <div data-testid="bot-runs">
      <BotRuns api={props.schedules} now={props.now} bot={props.bot.bot.id} onOpenSession={props.onOpenSession} onAllRuns={props.onAllRuns} />
    </div>
  );
  return (
    <Stack gap={4}>
      <Columns ratio="3:2" main={<ChatsCard {...props} />} side={runs} />
      <Columns ratio="3:2" main={<AboutCard bot={props.bot.bot} />} side={<UsageCard bot={props.bot} />} />
    </Stack>
  );
}

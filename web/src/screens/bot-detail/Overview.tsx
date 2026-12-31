import type { BotSession, BotView } from "../../design/contract/bots";
import { MEMORY_LIMIT_BYTES } from "../../design/contract/bots";
import type { BoardRun, SchedulesApi } from "../../design/contract/schedules";
import { Badge, Button, Card, Columns, DenseTable, KeyValue, Notice, ProgressBar, RowList, Skeleton, Stack, Text, type RowItem } from "../../design/primitives";
import { agoText } from "../chat/format";
import { RUN_LABEL, RUN_TONE, utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { formatCount, plural } from "../shared/format";
import { useResource } from "../shared/resource";
import { PAGE, sessionsOf, type BotDetailUi } from "./botDetail";
import { bytesText, harnessLine, memoryUsage } from "./format";

// The Overview of an agent's Advanced page (Spec 16 section 18.22, design bot-detail): its chats, the runs of its
// schedules, who it is, and how full its memory is.

export interface OverviewProps {
  bot: BotView;
  /** What the PC calls a harness; left out, its own name. */
  harnessName?: ((harness: string) => string) | undefined;
  ui: BotDetailUi;
  schedules: SchedulesApi;
  now: () => string;
  onOpenSession: (id: string) => void;
  onMore: () => void;
  /** Open the Runs view of this agent. */
  onAllRuns: () => void;
}

function AboutCard({ bot, harnessName }: { bot: BotView["bot"]; harnessName: ((harness: string) => string) | undefined }) {
  return (
    <Card title="About" headingLevel={2}>
      <Stack gap={3}>
        <Text>{bot.description}</Text>
        <KeyValue
          items={[
            { label: "Department", value: bot.department_name ?? "None" },
            { label: "Role", value: bot.kind === "father" ? "Chief of staff" : bot.is_head ? "Head of its department" : "Member" },
            { label: "Answers with", value: harnessLine(bot.harness, harnessName) },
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
    secondary: `${plural(session.message_count, "message")} · ${agoText(session.updated_at, now)}`,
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

function ChatsCard({ bot, ui, onOpenSession, onMore }: Pick<OverviewProps, "bot" | "ui" | "onOpenSession" | "onMore">) {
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

function UsageCard({ bot }: { bot: BotView }) {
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
            {`The agent holds ${bytesText(bot.stats.memory_bytes)}; the most is ${bytesText(MEMORY_LIMIT_BYTES)}. It cannot add notes until its memory is trimmed: ask it to, or edit the files.`}
          </Notice>
        ) : null}
      </Stack>
    </Card>
  );
}

/** Runs of the agent's schedules shown here; the Runs view has the rest. */
const RECENT_RUNS = 10;

/** The newest runs of its schedules. A run that opened a chat opens it; a command run has none and opens the Runs view. */
function RunsCard({ bot, schedules, now, onOpenSession, onAllRuns }: Pick<OverviewProps, "bot" | "schedules" | "now" | "onOpenSession" | "onAllRuns">) {
  const board = useResource((signal) => schedules.board("7d", bot.bot.id, null, signal), { now });
  const { state } = board;
  const rows = state.data?.runs.slice(0, RECENT_RUNS) ?? [];
  return (
    <Card title="Schedule runs" headingLevel={2}>
      {state.status === "loading" ? (
        <Skeleton label="Loading the schedule runs" rows={3} slow={state.slow} />
      ) : state.data === null ? (
        <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: board.retry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : (
        <Stack gap={3}>
          {rows.length === 0 ? (
            <Text tone="muted">{state.data.schedules.length === 0 ? "This agent has no schedule." : "No run in the last 7 days."}</Text>
          ) : (
            <DenseTable<BoardRun>
              label="Schedule runs"
              columns={[
                { key: "schedule", header: "Schedule", primary: true, clip: true, full: (run) => run.schedule_name, cell: (run) => run.schedule_name },
                { key: "started", header: "Started (UTC)", cell: (run) => <Text size="sm" variant="number">{utcText(run.started_at).replace(" UTC", "")}</Text> },
                { key: "state", header: "Status", cell: (run) => <Badge label={RUN_LABEL[run.status]} tone={RUN_TONE[run.status]} dot={run.status === "running"} /> },
              ]}
              rows={rows}
              rowKey={(run) => run.run_id}
              onOpen={(run) => (run.session_id ? onOpenSession(run.session_id) : onAllRuns())}
              openLabel={(run) => (run.session_id ? `Open the chat of the run started ${utcText(run.started_at)}` : `Open the runs of ${run.schedule_name}`)}
            />
          )}
          <Stack align="start">
            <Button variant="link" label="All runs and schedules" onPress={onAllRuns} />
          </Stack>
        </Stack>
      )}
    </Card>
  );
}

/** The chats beside the runs of its schedules, who the agent is and what it holds under them. Each column stacks its own
 * cards, so a short card leaves no gap under it. */
export function Overview(props: OverviewProps) {
  return (
    <Columns
      ratio="3:2"
      main={
        <>
          <ChatsCard {...props} />
          <AboutCard bot={props.bot.bot} harnessName={props.harnessName} />
        </>
      }
      side={
        <>
          <RunsCard {...props} />
          <UsageCard bot={props.bot} />
        </>
      }
    />
  );
}

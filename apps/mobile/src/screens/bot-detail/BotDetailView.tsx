import type { BotPage } from "../../api/bots";
import type { ScreenState } from "../../design/contract/common";
import type { RunInfo, ScheduleInfo } from "../../api/types";
import {
  Button,
  Code,
  Dot,
  GroupCard,
  GroupList,
  Notice,
  Parts,
  ProgressBar,
  Screen,
  Section,
  Skeleton,
  Stack,
  Text,
  WideButton,
  type DotTone,
} from "../../design/primitives";
import { agoText, shortAgo } from "../chat/format";
import { botStatus } from "../bots/format";
import { RUN_LABEL, RUN_TONE, STATUS_LABEL, nextText, problemText, triggerKindText, utcText } from "../schedules/format";
import { useNow } from "../shared/clock";
import { formatCount, plural } from "../shared/format";
import { PAGE, sessionsOf, type BotDetailUi, type Listing } from "./botDetail";
import { bytesText, harnessLine, memoryUsage, subtitleOf } from "./format";

// A bot on the phone and tablet, read only (S-22): its chats, its schedules and the latest runs of them, who it is and
// what it holds, as grouped lists. Its harness and model are text: the phone picks neither, and edits nothing.

const TONE: Record<string, DotTone> = { success: "success", warning: "warning", danger: "danger", info: "info" };

export interface BotDetailViewProps {
  state: ScreenState<BotPage>;
  ui: BotDetailUi;
  /** A phone's way back to the list; none beside the list on a tablet. */
  onBack?: (() => void) | undefined;
  onRetry: () => void;
  /** Chat: the bot's latest chat, or a new one. */
  onChat: () => void;
  chatting: boolean;
  /** What Chat could not do, as the PC said it. */
  refusal: string | null;
  onOpenSession: (id: string) => void;
  onOpenSchedule: (id: string) => void;
  onAllSchedules: () => void;
  onMore: (listing: Listing) => void;
}

function Chats({ page, ui, onOpenSession, onMore }: { page: BotPage; ui: BotDetailUi; onOpenSession: (id: string) => void; onMore: () => void }) {
  const now = useNow();
  const sessions = sessionsOf(page.view.sessions);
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

function Schedules({ items, onOpen, onAll }: { items: readonly ScheduleInfo[]; onOpen: (id: string) => void; onAll: () => void }) {
  return (
    <Section label="Schedules" count={items.length} link={{ label: "See all", context: "schedules", onPress: onAll }}>
      {items.length === 0 ? (
        <GroupCard>
          <Text tone="muted">This bot has no schedule.</Text>
        </GroupCard>
      ) : (
        <GroupList
          label="Schedules"
          rows={items.slice(0, 5).map((item) => ({
            id: item.id,
            title: item.name,
            muted: item.status === "paused" || item.status === "done",
            second: <Parts items={[STATUS_LABEL[item.status], item.trigger_text]} />,
            meta: `Next: ${nextText(item)}`,
            onPress: () => onOpen(item.id),
            openLabel: `Open ${item.name}`,
          }))}
        />
      )}
    </Section>
  );
}

function Runs({ runs, schedules, onOpenSession }: { runs: readonly RunInfo[]; schedules: readonly ScheduleInfo[]; onOpenSession: (id: string) => void }) {
  const now = useNow();
  const names = new Map(schedules.map((item) => [item.id, item.name]));
  return (
    <Section label="Latest runs" count={runs.length}>
      {runs.length === 0 ? (
        <GroupCard>
          <Text tone="muted">{schedules.length === 0 ? "This bot has no schedule." : "No run yet."}</Text>
        </GroupCard>
      ) : (
        <GroupList
          label="Latest runs"
          rows={runs.map((run) => {
            const session = run.session_id;
            return {
              id: run.run_id,
              lead: <Dot bare tone={TONE[RUN_TONE[run.status]] ?? "muted"} label={RUN_LABEL[run.status]} />,
              title: names.get(run.schedule_id) ?? run.schedule_id,
              second: <Parts items={[RUN_LABEL[run.status], triggerKindText(run)]} />,
              meta: problemText(run) || utcText(run.started_at),
              time: shortAgo(run.started_at, now),
              onPress: session ? () => onOpenSession(session) : undefined,
              openLabel: session ? "Open its chat" : undefined,
            };
          })}
        />
      )}
    </Section>
  );
}

function About({ page }: { page: BotPage }) {
  const { bot } = page.view;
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
          ]}
        />
      </Stack>
    </Section>
  );
}

function Usage({ page }: { page: BotPage }) {
  const { stats } = page.view;
  const usage = memoryUsage(stats.memory_bytes);
  return (
    <Section label="Memory and files">
      <Stack gap={3}>
        <GroupList
          label="Memory and files"
          rows={[
            { id: "skills", title: "Own skills", value: formatCount(stats.skills) },
            { id: "memory", title: "Memory files", value: formatCount(stats.memory_files) },
            { id: "files", title: "Files", value: formatCount(stats.files) },
          ]}
        />
        <GroupCard>
          <Text weight="medium">Memory</Text>
          <ProgressBar label="Memory used" value={usage.value} tone={usage.tone} />
          <Text size="sm" tone="muted">
            {usage.text}
          </Text>
        </GroupCard>
        {stats.over_limit ? (
          <Notice tone="warning" title="Memory is over its limit">
            {`The bot holds ${bytesText(stats.memory_bytes)}. It cannot add notes until its memory is trimmed: ask it to, or edit the files on the PC.`}
          </Notice>
        ) : null}
      </Stack>
    </Section>
  );
}

export function BotDetailView(props: BotDetailViewProps) {
  const { state, ui, onBack } = props;
  const now = useNow();
  const back = onBack ? { label: "Bots", onPress: onBack } : undefined;
  const page = state.data;
  if (state.status === "loading") {
    return (
      <Screen title="Bot" large back={back}>
        <Skeleton label="Loading the bot" slow={state.slow} shape="detail" />
      </Screen>
    );
  }
  if (page === null) {
    return (
      <Screen title="Bot" large back={back}>
        <Notice tone="danger" title="The bot did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const { bot } = page.view;
  const status = botStatus(bot);
  const files = page.view.memory;
  const shown = files.slice(0, ui.limits.memory);
  const more = files.length - shown.length;
  return (
    <Screen title={bot.name} large status={{ tone: bot.enabled ? "success" : "muted", label: status.label }} subtitle={subtitleOf(bot)} back={back}>
      <WideButton icon="message" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled || props.chatting} onPress={props.onChat} />
      {props.refusal ? (
        <Notice tone="danger" title="The chat did not open">
          {props.refusal}
        </Notice>
      ) : null}
      {state.stale && state.error ? (
        <Notice tone="warning" title="The bot could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {bot.enabled ? null : (
        <Notice tone="warning" title={`${bot.name} is off`}>
          <Stack gap={2}>
            <Text>A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on from a terminal on the PC.</Text>
            <Code label="Command">{`vth bots enable ${bot.id}`}</Code>
          </Stack>
        </Notice>
      )}
      <Stack gap={4}>
        <Chats page={page} ui={ui} onOpenSession={props.onOpenSession} onMore={() => props.onMore("sessions")} />
        <Schedules items={page.schedules} onOpen={props.onOpenSchedule} onAll={props.onAllSchedules} />
        <Runs runs={page.runs} schedules={page.schedules} onOpenSession={props.onOpenSession} />
        <About page={page} />
        <Usage page={page} />
        <Section label="Memory files" count={files.length}>
          <Stack gap={3}>
            <GroupList
              label="Memory files"
              rows={shown.map((file) => ({ id: file.name, title: file.name, mono: true, second: `${bytesText(file.bytes)} · ${agoText(file.updated_at, now)}` }))}
            />
            {more > 0 ? (
              <Stack gap={2}>
                <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(files.length)} memory files`}</Text>
                <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={() => props.onMore("memory")} />
              </Stack>
            ) : null}
          </Stack>
        </Section>
      </Stack>
    </Screen>
  );
}

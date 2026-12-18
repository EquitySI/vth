import type { BotView } from "../../design/contract/bots";
import type { SchedulesApi } from "../../design/contract/schedules";
import { Badge, Button, Card, HarnessBadge, Menu, Notice, RowList, Segmented, Stack, Text, type RowItem } from "../../design/primitives";
import { AVAILABILITY_WORD, availabilityOf, providerRows, unavailableReason, type HarnessRow } from "../chat/providers";
import { BotRuns } from "../schedules/BotRuns";
import { ChatsCard, type OverviewProps } from "./Overview";
import { ADVANCED_TABS, type BotTab } from "./botDetail";

// The tabs of an agent's page that UX-08j added (design agent-page): Sessions (its chats, and a new one with the harness
// picked from the providers), Schedules (the runs of its schedules) and Settings (the harness it answers with, each of
// the nine providers drawn with its own coloured mark and its state on this PC, then the Advanced parts: the profile
// files, the memory and the files).

/** The menu of New session: each provider, with Ready, Needs login or Not available; only a ready one can be picked. */
export function newSessionGroups(rows: readonly HarnessRow[], own: string | null) {
  return [
    {
      id: "harness",
      label: "Answer with",
      items: providerRows(rows).map((row) => {
        const word = AVAILABILITY_WORD[availabilityOf(row)];
        const reason = unavailableReason(row);
        return {
          id: row.name,
          label: row.display_name || row.name,
          icon: "bot" as const,
          detail: reason ? `${word}: ${reason.toLowerCase()}` : word,
          hint: row.name === own ? "Its own" : undefined,
          disabled: availabilityOf(row) !== "ready",
        };
      }),
    },
  ];
}

export interface SessionsTabProps extends OverviewProps {
  rows: readonly HarnessRow[];
  /** A new session of this agent, answering with this harness. */
  onNewSession: (harness: string) => unknown;
  /** What New session was refused, word for word. */
  refusal?: string | null | undefined;
}

export function SessionsTab(props: SessionsTabProps) {
  const { bot, rows } = props;
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Menu label="New session" icon="plus" groups={newSessionGroups(rows, bot.bot.harness.name)} onPick={props.onNewSession} disabled={!bot.bot.enabled || rows.length === 0} />
        <Text size="sm" tone="muted">
          A session opens in Chat. Home is always kept and only renewed.
        </Text>
      </Stack>
      {props.refusal ? (
        <Notice tone="danger" title="The session was not started">
          {props.refusal}
        </Notice>
      ) : null}
      <ChatsCard {...props} />
    </Stack>
  );
}

export function SchedulesTab({ bot, schedules, now, onOpenSession, onAllRuns, onAllSchedules }: { bot: BotView; schedules: SchedulesApi; now: () => string; onOpenSession: (id: string) => void; onAllRuns: () => void; onAllSchedules: () => void }) {
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Button variant="secondary" icon="calendar" label="All schedules" onPress={onAllSchedules} />
        <Text size="sm" tone="muted">{`The schedules of ${bot.bot.name} start a session of their own each time they run.`}</Text>
      </Stack>
      <div data-testid="bot-runs">
        <BotRuns api={schedules} now={now} bot={bot.bot.id} onOpenSession={onOpenSession} onAllRuns={onAllRuns} />
      </div>
    </Stack>
  );
}

function providerRow(row: HarnessRow, own: string | null, props: HarnessCardProps): RowItem {
  const availability = availabilityOf(row);
  const reason = unavailableReason(row);
  const here = row.name === own;
  const hint = availability === "needs-login" ? (row.hint ?? (row.login_hint ? `Sign in on this PC: ${row.login_hint}` : null)) : (row.hint ?? reason);
  return {
    id: row.name,
    primary: (
      <Stack direction="row" gap={2} align="center" wrap>
        <HarnessBadge harness={row.provider_id ?? row.name} size={20} />
        <Text weight="medium">
          {row.display_name || row.name}
        </Text>
        <Badge label={AVAILABILITY_WORD[availability]} tone={availability === "ready" ? "success" : availability === "needs-login" ? "warning" : "muted"} quiet />
        {here ? <Badge label="Its harness" tone="info" quiet /> : null}
      </Stack>
    ),
    secondary: availability === "ready" ? undefined : (hint ?? undefined),
    actionAt: "end" as const,
    action:
      here || availability !== "ready" || props.disabled ? undefined : (
        <Button size="sm" variant="secondary" label="Use" context={row.display_name || row.name} onPress={() => props.onUse(row.name)} />
      ),
  };
}

export interface HarnessCardProps {
  bot: BotView["bot"];
  rows: readonly HarnessRow[];
  onUse: (harness: string) => unknown;
  /** The chief's harness is set in its settings dialog only. */
  disabled?: boolean | undefined;
  refusal?: string | null | undefined;
}

/** The harness the agent answers with, among the providers of this PC. */
export function HarnessCard(props: HarnessCardProps) {
  const rows = providerRows(props.rows);
  return (
    <Card title="Harness" headingLevel={2}>
      <Stack gap={2}>
        <Text tone="muted">The program the agent answers with. One that is not ready on this PC cannot be picked; a new session starts with the one picked here.</Text>
        {props.refusal ? (
          <Notice tone="danger" title="The harness was not changed">
            {props.refusal}
          </Notice>
        ) : null}
        {rows.length === 0 ? <Text tone="muted">No harness is listed on this PC.</Text> : <RowList label="Harnesses" items={rows.map((row) => providerRow(row, props.bot.harness.name, props))} />}
      </Stack>
    </Card>
  );
}

const ADVANCED_WORD: Record<(typeof ADVANCED_TABS)[number], string> = { profile: "Profile", memory: "Memory", files: "Files" };

/** Settings' row of its Advanced parts: General (the harness and the settings dialog), then the profile, the memory and
 * the files, each its own address. */
export function AdvancedNav({ tab, onTab }: { tab: BotTab; onTab: (tab: BotTab) => void }) {
  return (
    <Segmented
      label="Settings part"
      size="sm"
      value={tab}
      onChange={(value) => onTab(value as BotTab)}
      options={[{ value: "settings", label: "General" }, ...ADVANCED_TABS.map((value) => ({ value, label: ADVANCED_WORD[value] }))]}
    />
  );
}

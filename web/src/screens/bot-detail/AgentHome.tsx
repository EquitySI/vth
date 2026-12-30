import type { BotSession } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, Heading, Icon, Notice, RowList, Skeleton, Spinner, Stack, Text, type IconName } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, plural } from "../shared/format";
import { NEED_WORD, formatUntil, type Automation, type NeedRow, type NeedsView } from "./agentPage";

// The Home tab of an agent (UX11-35, design agent-page): what needs the person (`bots needs`: failed runs, confirmations,
// share requests and questions) with how many are closed, its Automations (its schedules, each with Run now), and its latest
// sessions.

export interface AgentHomeProps {
  name: string;
  enabled: boolean;
  needs: NeedsView;
  needsState: ScreenState<NeedsView>;
  plans: ScreenState<Automation[]>;
  sessions: readonly BotSession[];
  /** The schedules Run now started that have not finished. */
  running: readonly string[];
  onRetryNeeds: () => void;
  onRetryPlans: () => void;
  onOpenSession: (id: string) => void;
  /** A share request opens the Skills tab, where it is answered. */
  onSkills: () => void;
  onRunNow: (id: string) => void;
  /** Left out where the schedules have no page of their own (the app). */
  onAllSchedules?: (() => void) | undefined;
  onAllSessions: () => void;
}

const NEED_ICON: Record<NeedRow["kind"], IconName> = { failed: "alert", confirmation: "shield", share: "layers", question: "message" };
const LATEST = 5;

function Needs(props: AgentHomeProps) {
  const now = useNow();
  const { needs, needsState } = props;
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="baseline" wrap>
        <Heading level={2}>Needs you</Heading>
        <Text size="sm" tone="muted">{`Closed ${needs.closed}`}</Text>
      </Stack>
      {needsState.status === "loading" ? (
        <Skeleton label="Loading what needs you" rows={2} slow={needsState.slow} />
      ) : needsState.data === null ? (
        <Notice tone="danger" title="What needs you did not load" action={{ label: "Try again", onPress: props.onRetryNeeds }}>
          {needsState.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : needs.items.length === 0 ? (
        <Text tone="muted">Nothing needs you.</Text>
      ) : (
        <RowList
          label="What needs you"
          items={needs.items.map((need) => ({
            id: need.id,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Icon name={NEED_ICON[need.kind]} size={14} />
                <Text weight="medium">{need.title}</Text>
              </Stack>
            ),
            secondary: need.detail,
            trailing: (
              <>
                <Badge label={NEED_WORD[need.kind]} tone={need.kind === "failed" ? "danger" : "info"} quiet />
                <Text size="sm" tone="muted">{formatAgo(need.at, now)}</Text>
              </>
            ),
            onPress: need.session ? () => props.onOpenSession(need.session as string) : need.kind === "share" ? props.onSkills : undefined,
            openLabel: `Open ${need.title}`,
          }))}
        />
      )}
    </Stack>
  );
}

function Automations(props: AgentHomeProps) {
  const now = useNow();
  const { plans } = props;
  const items = plans.data ?? [];
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="baseline" wrap>
        <Heading level={2}>Automations</Heading>
        {items.length > 0 && props.onAllSchedules ? <Button variant="link" size="sm" label="All schedules" onPress={props.onAllSchedules} /> : null}
      </Stack>
      {plans.status === "loading" ? (
        <Skeleton label="Loading the automations" rows={2} slow={plans.slow} />
      ) : plans.data === null ? (
        <Notice tone="danger" title="The automations did not load" action={{ label: "Try again", onPress: props.onRetryPlans }}>
          {plans.error?.message ?? "The PC did not answer."}
        </Notice>
      ) : items.length === 0 ? (
        <Text tone="muted">{`Ask ${props.name} in chat to run something on a schedule or when something happens.`}</Text>
      ) : (
        <RowList
          label="Automations"
          items={items.map((item) => ({
            id: item.id,
            primary: <Text weight="medium">{item.name}</Text>,
            secondary: `${item.when} · ${item.enabled ? `Next ${formatUntil(item.next_run_at, now)}` : "Paused"}`,
            actionAt: "end" as const,
            action:
              item.running || props.running.includes(item.id) ? (
                <Spinner label={`${item.name} is running`} />
              ) : (
                <Button variant="secondary" size="sm" label="Run now" context={item.name} disabled={!props.enabled} onPress={() => props.onRunNow(item.id)} />
              ),
          }))}
        />
      )}
    </Stack>
  );
}

function Latest(props: AgentHomeProps) {
  const now = useNow();
  const sessions = [...props.sessions].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const shown = sessions.slice(0, LATEST);
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="baseline" wrap>
        <Heading level={2}>Latest sessions</Heading>
        {sessions.length > shown.length ? <Button variant="link" size="sm" label={`Show all ${sessions.length}`} onPress={props.onAllSessions} /> : null}
      </Stack>
      {shown.length === 0 ? (
        <Text tone="muted">No session yet. Its Home session starts when you first talk to it.</Text>
      ) : (
        <RowList
          label="Latest sessions"
          items={shown.map((session) => ({
            id: session.id,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Text weight="medium">{session.title}</Text>
                {session.home ? <Badge label="Home" quiet /> : null}
                {session.schedule_id ? <Badge label="Scheduled" quiet /> : null}
              </Stack>
            ),
            secondary: `${plural(session.message_count, "message")} · ${formatAgo(session.updated_at, now)}`,
            onPress: () => props.onOpenSession(session.id),
            openLabel: `Open ${session.title}`,
          }))}
        />
      )}
    </Stack>
  );
}

export function AgentHome(props: AgentHomeProps) {
  return (
    <Stack gap={5}>
      <Needs {...props} />
      <Automations {...props} />
      <Latest {...props} />
    </Stack>
  );
}

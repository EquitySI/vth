import type { ReactNode } from "react";
import type { BotSession } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, CellLink, CellText, DataTable, EmptyState, Notice, RowList, SearchField, Skeleton, Stack, StatusChip, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, plural } from "../shared/format";
import { formatUntil, sessionsFound, type Automation } from "./agentPage";

// The Sessions and Schedules tabs of an agent (UX11-35, design agent-page). Sessions: a search over its sessions, Renew
// Home, and each session opening in Chat. Schedules: a table of its schedules, each opening on `/schedules`, with Run now,
// and the runs of the last 7 days under it.

export interface AgentSessionsProps {
  name: string;
  sessions: readonly BotSession[];
  query: string;
  onQuery: (value: string) => void;
  onOpenSession: (id: string) => void;
  /** Renew Home is offered when the agent has a Home session. */
  onRenew: () => void;
  enabled: boolean;
}

export function AgentSessions(props: AgentSessionsProps) {
  const now = useNow();
  const found = sessionsFound(props.sessions, props.query);
  const home = props.sessions.some((session) => session.home);
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={3} align="center" wrap>
        <SearchField label="Search sessions" value={props.query} onChange={props.onQuery} />
        {home ? <Button variant="secondary" icon="refresh" label="Renew Home" disabled={!props.enabled} onPress={props.onRenew} /> : null}
        <Text size="sm" tone="muted" announce>
          {props.query.trim() === "" ? plural(props.sessions.length, "session") : `${found.length} of ${props.sessions.length}`}
        </Text>
      </Stack>
      {props.sessions.length === 0 ? (
        <EmptyState icon="message" title="No session yet" headingLevel={3}>
          <Text tone="muted">{`Start one with New session. ${props.name}'s Home session starts when you first talk to it.`}</Text>
        </EmptyState>
      ) : found.length === 0 ? (
        <EmptyState icon="search" title="No session matches" headingLevel={3}>
          <Text tone="muted">Change the search to see more sessions.</Text>
        </EmptyState>
      ) : (
        <RowList
          label={`Sessions of ${props.name}`}
          items={found.map((session) => ({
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

export interface AgentSchedulesProps {
  name: string;
  enabled: boolean;
  plans: ScreenState<Automation[]>;
  running: readonly string[];
  onRetry: () => void;
  onOpen: (id: string) => void;
  onRunNow: (id: string) => void;
  onAllSchedules: () => void;
  /** The runs of its schedules. */
  runs?: ReactNode;
}

export function AgentSchedules(props: AgentSchedulesProps) {
  const now = useNow();
  const { plans } = props;
  const busy = (item: Automation) => item.running || props.running.includes(item.id);
  const table =
    plans.status === "loading" ? (
      <Skeleton label="Loading the schedules" rows={4} slow={plans.slow} />
    ) : plans.data === null ? (
      <Notice tone="danger" title="The schedules did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        {plans.error?.message ?? "The PC did not answer."}
      </Notice>
    ) : (
      <DataTable<Automation>
        label={`Schedules of ${props.name}`}
        rows={plans.data}
        rowKey={(item) => item.id}
        columns={[
          {
            id: "name",
            label: "Schedule",
            priority: 1,
            minWidth: 200,
            primary: true,
            render: (item, cell) => (
              <CellLink keep onPress={() => props.onOpen(item.id)} tab={cell.tab} label={`Open ${item.name}`}>
                {item.name}
              </CellLink>
            ),
          },
          { id: "when", label: "When", priority: 1, width: 260, render: (item) => <CellText>{item.when}</CellText> },
          { id: "next", label: "Next run", priority: 2, width: 140, render: (item) => <CellText tone="muted">{item.enabled ? formatUntil(item.next_run_at, now) : EMPTY}</CellText> },
          {
            id: "state",
            label: "Status",
            priority: 1,
            width: 120,
            render: (item) =>
              busy(item) ? <StatusChip label="Running" tone="info" icon="play" /> : item.enabled ? <StatusChip label="On" tone="success" icon="check" /> : <StatusChip label="Paused" tone="warning" icon="pause" />,
          },
        ]}
        onOpen={(item) => props.onOpen(item.id)}
        rowMenu={(item) => [{ id: "run", items: [{ id: "run", label: "Run now", icon: "play", disabled: !props.enabled || busy(item) }] }]}
        onRowAction={(item, action) => (action === "run" ? props.onRunNow(item.id) : undefined)}
        empty={
          <EmptyState icon="calendar" title="No schedules yet" headingLevel={3}>
            <Text tone="muted">{`Ask ${props.name} in chat to run something on a schedule or when something happens.`}</Text>
          </EmptyState>
        }
        footer={{ total: plans.data.length, noun: "schedules" }}
      />
    );
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Button variant="secondary" icon="calendar" label="All schedules" onPress={props.onAllSchedules} />
        <Text size="sm" tone="muted">{`The schedules of ${props.name} start a session of their own each time they run.`}</Text>
      </Stack>
      {table}
      {props.runs}
    </Stack>
  );
}

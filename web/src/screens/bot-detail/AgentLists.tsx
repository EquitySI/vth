import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { Button, CellLink, CellText, DataTable, EmptyState, Notice, Skeleton, Stack, StatusChip, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY } from "../shared/format";
import { formatUntil, type Automation } from "./agentPage";

// The Schedules tab of an agent (UX11-35, design agent-page): a table of its schedules, each opening on `/schedules`, with
// Run now, and the runs of the last 7 days under it.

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
        <Text size="sm" tone="muted">{`A schedule of ${props.name} starts a session of its own each time it runs; one that runs a command keeps a log.`}</Text>
      </Stack>
      {table}
      {props.runs}
    </Stack>
  );
}

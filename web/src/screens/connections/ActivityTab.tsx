import type { ActingCall, ConnectionsView } from "../../design/contract/connections";
import { Badge, Button, EmptyState, Select, Stack, Table, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import { LOG_PAGE, logOf, resultTone, type ConnectionsUi } from "./connections";

// The acting log (Spec 38 section 7.4.6, `export actions log`): every acting call, refusals included, and every
// confirm, deny and revoke. It never holds a key, a confirm code or free text.

export function ActivityTab({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const now = useNow();
  if (data.log.length === 0) {
    return (
      <EmptyState icon="clock" title="No acting calls yet">
        <Text tone="muted">
          Every call of an acting tool is written here, refusals too, and so is every confirm, deny and revoke.
        </Text>
      </EmptyState>
    );
  }
  const rows = logOf(data.log, ui.logKey);
  const visible = rows.slice(0, ui.shown.log);
  const keyOptions = [
    { value: "", label: "All keys" },
    ...[...new Map(data.log.map((entry) => [entry.key_id, entry.key_name])).entries()].map(([value, label]) => ({ value, label })),
  ];
  return (
    <Stack gap={4}>
      <Stack direction="row" gap={3} align="end" wrap>
        <Select label="Key" value={ui.logKey} options={keyOptions} onChange={actions.onLogKey} />
        <Text tone="muted">{`${formatCount(rows.length)} calls, newest first. Updated every 10 s while this page is open.`}</Text>
      </Stack>
      <Table
        label="Acting log"
        rows={visible}
        rowKey={(row) => String(row.seq)}
        highlight={(row) => ui.fresh.includes(`call:${row.seq}`)}
        columns={[
          { key: "at", header: "When", primary: true, cell: (row: ActingCall) => formatAgo(row.at, now) },
          { key: "key", header: "Key", cell: (row: ActingCall) => row.key_name },
          { key: "tool", header: "Tool", cell: (row: ActingCall) => <Text variant="mono">{row.tool}</Text> },
          {
            key: "result",
            header: "Result",
            cell: (row: ActingCall) =>
              row.result === "ok" ? (
                <Badge label="Done" tone={resultTone(row.result)} icon="check" />
              ) : (
                <Badge label={row.result} tone={resultTone(row.result)} icon="alert" />
              ),
          },
          {
            key: "proposal",
            header: "Proposal",
            optional: true,
            cell: (row: ActingCall) => (row.proposal_id ? <Text variant="mono">{row.proposal_id}</Text> : <Text tone="muted">-</Text>),
          },
          { key: "peer", header: "From", optional: true, cell: (row: ActingCall) => <Text variant="mono">{row.peer}</Text> },
        ]}
      />
      {rows.length > visible.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Button
            variant="secondary"
            label={`Show ${Math.min(LOG_PAGE, rows.length - visible.length)} more`}
            onPress={() => actions.onMore("log")}
          />
          <Text size="sm" tone="muted">{`Showing ${formatCount(visible.length)} of ${formatCount(rows.length)} calls`}</Text>
        </Stack>
      ) : null}
    </Stack>
  );
}

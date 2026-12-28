import type { ActingCall, ConnectionsView } from "../../design/contract/connections";
import { Button, CellText, DataTable, EmptyState, Select, Stack, StatusChip, Text, useColumnChoice, type DataColumn } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import { LOG_PAGE, logOf, resultTone, type ConnectionsUi } from "./connections";

// The acting log (Spec 38 section 7.4.6, `export actions log`): every acting call, refusals included, and every
// confirm, deny and revoke. It never holds a key, a confirm code or free text.

function logColumns(now: Date): DataColumn<ActingCall>[] {
  return [
    { id: "at", label: "When", priority: 1, width: 130, primary: true, render: (row) => <CellText>{formatAgo(row.at, now)}</CellText> },
    { id: "key", label: "Key", priority: 1, width: 160, render: (row) => <CellText>{row.key_name}</CellText> },
    { id: "tool", label: "Tool", priority: 1, minWidth: 180, render: (row) => <CellText mono>{row.tool}</CellText> },
    { id: "result", label: "Result", priority: 1, width: 130, render: (row) => <StatusChip label={row.result === "ok" ? "Done" : row.result} tone={resultTone(row.result)} /> },
    { id: "proposal", label: "Proposal", priority: 3, width: 150, render: (row) => <CellText mono tone="muted">{row.proposal_id ?? "-"}</CellText> },
    { id: "peer", label: "From", priority: 3, width: 150, render: (row) => <CellText mono tone="muted">{row.peer}</CellText> },
  ];
}

export function ActivityTab({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const now = useNow();
  const choice = useColumnChoice("connections-log");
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
      <DataTable
        label="Acting log"
        columns={logColumns(now)}
        rows={visible}
        rowKey={(row) => String(row.seq)}
        choice={choice}
        fresh={(row) => ui.fresh.includes(`call:${row.seq}`)}
        footer={{ total: rows.length, noun: "calls" }}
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

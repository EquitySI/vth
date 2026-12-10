import type { ConnectionsView, ExportKeyRow } from "../../design/contract/connections";
import { Badge, Button, EmptyState, Stack, Table, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDate } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import { KEY_STATE, TOPICS, TOPIC_TITLE, keyCounts, untilText, type ConnectionsUi } from "./connections";

// The export keys (Spec 16 section 18.27, Spec 38 section 2): who may read this PC's data, what each key may
// read, when it ends and when it was last used. A key's secret is never here: only its last four characters.

export function KeysTab({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  if (data.keys.length === 0) {
    return (
      <EmptyState
        icon="key"
        title="No export keys"
        action={{ label: "Create export key", onPress: actions.onOpenCreate }}
      >
        <Text tone="muted">
          An export key lets a program on this computer or network read your orders, accounts, executions, paper
          trading and runs. Nothing uses one yet.
        </Text>
      </EmptyState>
    );
  }
  const counts = keyCounts(data.keys);
  const visible = data.keys.slice(0, ui.shown.keys);
  return (
    <Stack gap={4}>
      <Stack direction="row" gap={3} align="center" wrap>
        <Text tone="muted">
          {`${formatCount(counts.active)} active, ${formatCount(counts.revoked)} revoked, ${formatCount(counts.expired)} expired. A key is read-only unless you also give it a grant.`}
        </Text>
        {counts.active > 0 ? (
          <Button variant="secondary" size="sm" icon="trash" label="Revoke all keys" onPress={actions.onAskRevokeKeys} />
        ) : null}
      </Stack>
      <Table
        label="Export keys"
        rows={visible}
        rowKey={(row) => row.id}
        columns={columns(actions)}
        muted={(row) => row.state !== "active"}
        onOpen={(row) => actions.onAskClients(row.id)}
        openLabel={(row) => `Clients of ${row.name}`}
      />
      {data.keys.length > visible.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Button
            variant="secondary"
            label={`Show ${Math.min(10, data.keys.length - visible.length)} more`}
            onPress={() => actions.onMore("keys")}
          />
          <Text size="sm" tone="muted">{`Showing ${formatCount(visible.length)} of ${formatCount(data.keys.length)} keys`}</Text>
        </Stack>
      ) : null}
    </Stack>
  );
}

function columns(actions: ConnectionsActions) {
  return [
    {
      key: "name",
      header: "Name",
      primary: true,
      cell: (row: ExportKeyRow) => (
        <Stack gap={1}>
          <Text weight="medium">{row.name}</Text>
          <Text size="sm" tone="muted" variant="mono">{`Ends in ${row.hint}`}</Text>
        </Stack>
      ),
    },
    { key: "state", header: "State", cell: (row: ExportKeyRow) => <StateBadge row={row} /> },
    { key: "topics", header: "Can read", cell: (row: ExportKeyRow) => <Topics row={row} /> },
    {
      key: "origins",
      header: "Web origins",
      optional: true,
      cell: (row: ExportKeyRow) => <Origins row={row} />,
    },
    { key: "expires", header: "Ends", optional: true, cell: (row: ExportKeyRow) => <Expiry row={row} /> },
    { key: "used", header: "Last used", cell: (row: ExportKeyRow) => <LastUsed row={row} /> },
    {
      key: "uses",
      header: "Uses",
      align: "end" as const,
      optional: true,
      cell: (row: ExportKeyRow) => <Text nowrap>{formatCount(row.use_count)}</Text>,
    },
    {
      key: "revoke",
      header: "Revoke",
      cell: (row: ExportKeyRow) =>
        row.state === "active" ? (
          <Button variant="secondary" size="sm" label="Revoke" context={row.name} popup="dialog" onPress={() => actions.onAskRevokeKey(row.id)} />
        ) : (
          <Text tone="muted">-</Text>
        ),
    },
  ];
}

function StateBadge({ row }: { row: ExportKeyRow }) {
  const state = KEY_STATE[row.state];
  return <Badge label={state.label} tone={state.tone} dot={row.state === "active"} />;
}

/** The first origin, and how many more: the rest are in the clients of the key. A long list never decides the
 * width of the table. */
function Origins({ row }: { row: ExportKeyRow }) {
  const [first, ...rest] = row.origins;
  if (first === undefined) {
    return <Text tone="muted">None</Text>;
  }
  return (
    <Stack gap={1}>
      <Text variant="mono" nowrap>
        {first}
      </Text>
      {rest.length > 0 ? (
        <Text size="sm" tone="muted">
          {`and ${formatCount(rest.length)} more`}
        </Text>
      ) : null}
    </Stack>
  );
}

function Topics({ row }: { row: ExportKeyRow }) {
  if (row.topics.length === TOPICS.length) {
    return <Badge quiet label="All five topics" />;
  }
  return (
    <Stack direction="row" gap={1} wrap>
      {row.topics.map((topic) => (
        <Badge key={topic} quiet label={TOPIC_TITLE[topic]} />
      ))}
    </Stack>
  );
}

function Expiry({ row }: { row: ExportKeyRow }) {
  const now = useNow();
  if (row.state === "revoked") {
    return <Text tone="muted" nowrap>Revoked</Text>;
  }
  return <Text>{row.expires_at ? `${formatDate(row.expires_at)}, ${untilText(row.expires_at, now)}` : "Never"}</Text>;
}

function LastUsed({ row }: { row: ExportKeyRow }) {
  const now = useNow();
  if (!row.last_used_at) {
    return <Text tone="muted">Never used</Text>;
  }
  const from = row.last_origin ?? row.last_ip;
  return (
    <Stack gap={1}>
      <Text>{formatAgo(row.last_used_at, now)}</Text>
      {from ? (
        <Text size="sm" tone="muted" variant="mono" nowrap>
          {from}
        </Text>
      ) : null}
    </Stack>
  );
}

import type { ConnectionsView, ExportKeyRow } from "../../design/contract/connections";
import {
  Button,
  CellButton,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  ListToolbar,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  useT,
  type DataColumn,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDate } from "../shared/format";
import type { ConnectionsActions } from "./ConnectionsActions";
import { KEY_STATE, TOPICS, TOPIC_TITLE, keyCounts, untilText, type ConnectionsUi } from "./connections";

// The export keys (Spec 16 section 18.27, Spec 38 section 2): who may read this PC's data, what each key may
// read, when it ends and when it was last used. A key's secret is never here: only its last four characters.

export function KeysTab({ data, ui, actions }: { data: ConnectionsView; ui: ConnectionsUi; actions: ConnectionsActions }) {
  const now = useNow();
  const t = useT();
  const choice = useColumnChoice("connections-keys");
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
  const all = KEY_CHOICES.map((column) => column.id);
  return (
    <Stack gap={2}>
      <ListToolbar
        label="Export keys"
        lead={<Text size="sm" tone="muted">A key is read-only unless you also give it a grant.</Text>}
        count={`${formatCount(counts.active)} active, ${formatCount(counts.revoked)} revoked, ${formatCount(counts.expired)} expired`}
        columns={{
          items: KEY_CHOICES,
          visible: choice.wanted ?? all,
          noRoom: choice.noRoom,
          onToggle: (id) => choice.toggle(id, all),
          onReset: choice.reset,
        }}
        end={
          counts.active > 0 ? (
            <Button variant="secondary" icon="trash" label="Revoke all keys" popup="dialog" onPress={actions.onAskRevokeKeys} />
          ) : null
        }
      />
      <DataTable
        label="Export keys"
        columns={keyColumns(now, actions, t)}
        rows={visible}
        rowKey={(row) => row.id}
        choice={choice}
        onOpen={(row) => actions.onAskClients(row.id)}
        openLabel={(row) => `Clients of ${row.name}`}
        footer={{ total: data.keys.length, noun: "keys" }}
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

const KEY_CHOICES = [
  { id: "name", label: "Name", locked: true },
  { id: "hint", label: "Key" },
  { id: "state", label: "State" },
  { id: "topics", label: "Can read" },
  { id: "origins", label: "Web origins" },
  { id: "expires", label: "Ends" },
  { id: "used", label: "Last used" },
  { id: "from", label: "From" },
  { id: "uses", label: "Uses" },
  { id: "revoke", label: "Revoke" },
];

type Translate = ReturnType<typeof useT>;

/** The topics in words, for the cell and its hover: each one is translated before they are joined. */
const topicsText = (row: ExportKeyRow, t: Translate): string =>
  row.topics.length === TOPICS.length ? t("All five topics") : row.topics.map((topic) => t(TOPIC_TITLE[topic])).join(", ");

/** The first origin, and how many more: the rest are in the clients of the key. A long list never decides the
 * width of the table. */
const originsText = (row: ExportKeyRow): string => {
  const [first, ...rest] = row.origins;
  if (first === undefined) {
    return "None";
  }
  return rest.length > 0 ? `${first} and ${formatCount(rest.length)} more` : first;
};

const expiryText = (row: ExportKeyRow, now: Date): string => {
  if (row.state === "revoked") {
    return "Revoked";
  }
  return row.expires_at ? `${formatDate(row.expires_at)}, ${untilText(row.expires_at, now)}` : "Never";
};

const fromText = (row: ExportKeyRow): string | null => (row.last_used_at ? (row.last_origin ?? row.last_ip ?? null) : null);

function keyColumns(now: Date, actions: ConnectionsActions, t: Translate): DataColumn<ExportKeyRow>[] {
  // A key that no longer works reads muted; its state says why in words.
  const tone = (row: ExportKeyRow) => (row.state === "active" ? undefined : ("muted" as const));
  return [
    {
      id: "name",
      label: "Name",
      priority: 1,
      minWidth: 152,
      primary: true,
      title: (row) => row.name,
      render: (row, cell) => (
        <CellLink tab={cell.tab} label={`Clients of ${row.name}`} onPress={() => actions.onAskClients(row.id)}>
          {row.name}
        </CellLink>
      ),
    },
    {
      id: "hint",
      label: "Key",
      priority: 2,
      width: 56,
      hint: "The last four characters of the key. The key itself is shown once, when it is made.",
      render: (row) => <CellText mono tone="muted">{`\u2026${row.hint}`}</CellText>,
    },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 100,
      render: (row) => <StatusChip label={KEY_STATE[row.state].label} tone={KEY_STATE[row.state].tone} />,
    },
    {
      id: "topics",
      label: "Can read",
      priority: 2,
      width: 140,
      title: (row) => topicsText(row, t),
      render: (row) => <CellText tone={tone(row)}>{topicsText(row, t)}</CellText>,
    },
    {
      id: "origins",
      label: "Web origins",
      priority: 3,
      width: 132,
      title: (row) => (row.origins.length > 0 ? row.origins.join(", ") : undefined),
      render: (row) => (
        <CellText mono={row.origins.length > 0} tone={row.origins.length > 0 ? tone(row) : "muted"}>
          {originsText(row)}
        </CellText>
      ),
    },
    {
      id: "expires",
      label: "Ends",
      priority: 2,
      width: 176,
      title: (row) => expiryText(row, now),
      render: (row) => <CellText tone={tone(row)}>{expiryText(row, now)}</CellText>,
    },
    {
      id: "used",
      label: "Last used",
      priority: 1,
      width: 96,
      render: (row) =>
        row.last_used_at ? <CellText tone={tone(row)}>{formatAgo(row.last_used_at, now)}</CellText> : <CellText tone="muted">Never used</CellText>,
    },
    {
      id: "from",
      label: "From",
      priority: 3,
      width: 132,
      title: (row) => fromText(row) ?? undefined,
      render: (row) => {
        const from = fromText(row);
        return from ? <CellText mono tone={tone(row)}>{from}</CellText> : <CellText tone="muted">-</CellText>;
      },
    },
    { id: "uses", label: "Uses", priority: 3, align: "end", width: 54, render: (row) => <CellText number tone={tone(row)}>{formatCount(row.use_count)}</CellText> },
    {
      id: "revoke",
      label: "Revoke",
      priority: 1,
      width: 76,
      render: (row, cell) =>
        row.state === "active" ? (
          <CellButton label="Revoke" context={row.name} popup="dialog" tab={cell.tab} onPress={() => actions.onAskRevokeKey(row.id)} />
        ) : (
          <CellText tone="muted">-</CellText>
        ),
    },
  ];
}

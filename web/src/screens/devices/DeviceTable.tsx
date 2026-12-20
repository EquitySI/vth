import type { RemoteDevice } from "../../design/contract/devices";
import {
  Badge,
  Stack,
  CellLine,
  CellText,
  DataTable,
  ListToolbar,
  StatusChip,
  useColumnChoice,
  type DataColumn,
} from "../../design/primitives";
import { formatAgo, formatDate, plural } from "../shared/format";
import {
  IDLE_LIMIT_DAYS,
  PLATFORM_WORDS,
  SCOPE_WORDS,
  idleDays,
  idleDaysLeft,
  idleExpiresIn,
  refusedLine,
  scopeOf,
} from "./devices";
import type { DevicesViewProps } from "./DevicesView";

// The table of paired devices on Devices: active ones, and the revoked ones under their own heading.

function deviceColumns(now: Date, fresh: readonly string[], revoked: boolean): DataColumn<RemoteDevice>[] {
  const columns: (DataColumn<RemoteDevice> | null)[] = [
    {
      id: "name",
      label: "Device",
      priority: 1,
      minWidth: 180,
      primary: true,
      title: (device) => (device.label ? `${device.name}, ${device.label}` : device.name),
      render: (device) => <CellText strong tone={device.revoked ? "muted" : undefined}>{device.name}</CellText>,
    },
    {
      id: "platform",
      label: "Kind",
      priority: 2,
      width: 120,
      render: (device) => <CellText icon={PLATFORM_WORDS[device.platform].icon}>{PLATFORM_WORDS[device.platform].label}</CellText>,
    },
    {
      id: "scope",
      label: "Scope",
      priority: 2,
      width: 100,
      title: (device) => SCOPE_WORDS[scopeOf(device)].summary,
      render: (device) => <Badge label={scopeOf(device)} tone={device.revoked ? "muted" : "info"} icon="shield" quiet />,
    },
    { id: "seen", label: "Last seen", priority: 1, width: 110, render: (device) => <CellText tone={device.revoked ? "muted" : undefined}>{formatAgo(device.last_seen, now)}</CellText> },
    { id: "ip", label: "Last address", priority: 3, width: 130, render: (device) => <CellText mono tone="muted">{device.last_ip}</CellText> },
    revoked
      ? null
      : {
          id: "idle",
          label: "Idle limit",
          priority: 3,
          width: 140,
          title: () => `Revoked after ${IDLE_LIMIT_DAYS} days without a request`,
          render: (device) => {
            const days = idleExpiresIn(device, now);
            return <CellText number tone={days !== null && days <= 14 ? "warning" : "muted"}>{days === null ? "" : days === 0 ? "expires now" : `expires in ${plural(days, "day")}`}</CellText>;
          },
        },
    { id: "created", label: "Paired", priority: 3, width: 110, render: (device) => <CellText number tone="muted">{formatDate(device.created)}</CellText> },
    { id: "state", label: "State", priority: 1, width: 260, title: (device) => stateWords(device, now), render: (device) => <DeviceState device={device} now={now} fresh={fresh.includes(device.id)} /> },
  ];
  return columns.filter((column): column is DataColumn<RemoteDevice> => column !== null);
}

function stateWords(device: RemoteDevice, now: Date): string {
  if (device.revoked) {
    const revoked = device.revoked_at ? `Revoked, ${formatAgo(device.revoked_at, now)}` : "Revoked";
    return device.refused_at ? `${revoked}; dialed in ${formatAgo(device.refused_at, now)} and was refused` : revoked;
  }
  const left = idleDaysLeft(device, now);
  return left === null ? "Active" : `Idle ${plural(idleDays(device, now), "day")}, ${left === 0 ? "revoked on its next request" : `revoked in ${plural(left, "day")}`}`;
}

const DEVICE_CHOICES = [
  { id: "name", label: "Device", locked: true },
  { id: "platform", label: "Kind" },
  { id: "scope", label: "Scope" },
  { id: "seen", label: "Last seen" },
  { id: "ip", label: "Last address" },
  { id: "idle", label: "Idle limit" },
  { id: "created", label: "Paired" },
  { id: "state", label: "State" },
];

export interface DeviceTableProps extends DevicesViewProps {
  label: string;
  rows: RemoteDevice[];
  now: Date;
  fresh: readonly string[];
  remote: boolean;
}

export function DeviceTable(props: DeviceTableProps) {
  const { label, rows, now, fresh, remote } = props;
  const revoked = rows.every((device) => device.revoked);
  const choices = revoked ? DEVICE_CHOICES.filter((column) => column.id !== "idle") : DEVICE_CHOICES;
  const choice = useColumnChoice(revoked ? "devices-revoked" : "devices");
  return (
    <Stack gap={2}>
      <ListToolbar
        label={label}
        count={plural(rows.length, "device")}
        columns={{
          items: choices,
          visible: choice.wanted ?? choices.map((column) => column.id),
          noRoom: choice.noRoom,
          onToggle: (id) => choice.toggle(id, choices.map((column) => column.id)),
          onReset: choice.reset,
        }}
      />
      <DataTable
        label={label}
        columns={deviceColumns(now, fresh, revoked)}
        rows={rows}
        rowKey={(device) => device.id}
        choice={choice}
        fresh={(device) => fresh.includes(device.id)}
        onOpen={(device) => props.onAskDetail(device.id)}
        openLabel={(device) => `Details of ${device.name}`}
        rowMenu={(device) =>
          device.revoked || remote
            ? []
            : [
                {
                  id: "verbs",
                  items: [
                    ...(props.onAskRename ? [{ id: "rename", label: "Rename", icon: "edit" as const }] : []),
                    { id: "revoke", label: "Revoke", icon: "close" as const, danger: true },
                  ],
                },
              ]
        }
        onRowAction={(device, action) => (action === "rename" ? props.onAskRename?.(device.id) : props.onAskRevoke(device.id))}
        footer={{ total: rows.length, noun: "devices" }}
      />
    </Stack>
  );
}

function DeviceState({ device, now, fresh }: { device: RemoteDevice; now: Date; fresh: boolean }) {
  if (device.revoked) {
    return (
      <CellLine>
        <StatusChip label="Revoked" tone="muted" />
        {device.refused_at ? null : <CellText tone="muted">{device.revoked_at ? formatAgo(device.revoked_at, now) : ""}</CellText>}
        {device.refused_at ? (
          <StatusChip label={`Refused ${formatAgo(device.refused_at, now)}`} tone="warning" icon="lock" reason={`It dialed in and was told: ${refusedLine(device)}`} reasonTitle="Why" />
        ) : null}
      </CellLine>
    );
  }
  const left = idleDaysLeft(device, now);
  return (
    <CellLine>
      {left === null ? <StatusChip label="Active" tone="success" /> : <StatusChip label={`Idle ${plural(idleDays(device, now), "day")}`} tone="warning" icon="clock" />}
      {left === null ? null : <CellText tone="warning">{left === 0 ? "Revoked on its next request" : `Revoked in ${plural(left, "day")}`}</CellText>}
      {fresh ? <StatusChip label="Just paired" tone="info" icon="sparkles" /> : null}
    </CellLine>
  );
}

/** The question that is open: revoke a device, or give it another name. */

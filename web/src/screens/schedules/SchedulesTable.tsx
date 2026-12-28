import type { ReactNode } from "react";
import type { ScheduleItem, SchedulesFilters, SchedulesView as SchedulesData } from "../../design/contract/schedules";
import {
  CellLine,
  CellLink,
  CellText,
  DataTable,
  ListToolbar,
  RowSwitch,
  RunStrip,
  Stack,
  StatusChip,
  useColumnChoice,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import { plural } from "../shared/format";
import { RUN_LABEL, STATUS_LABEL, nextText, utcText, zoneOf } from "./format";
import { NodeName } from "../workers/parts";
import { nodeOf, type ScheduleNodes } from "./node";
import type { SchedulesUi } from "./schedules";

// The PC's list of schedules (UX11-16), the list pattern of every PC list: one toolbar with the Agent and State
// filters as removable chips, the count and Columns; the table with the State chip; a row menu with Run now, Edit and
// Copy id; and the footer with the total.

export interface SchedulesTableProps {
  data: SchedulesData;
  ui: SchedulesUi;
  /** The main and its workers, for the names in Runs on; null until read, or when no schedule names a worker. */
  nodes: ScheduleNodes | null;
  /** The list pane of a tablet: no Edit. */
  compact: boolean;
  /** Drawn when no row is left: no schedule yet, or none that matches. */
  empty: ReactNode;
  onFilter: (change: Partial<SchedulesFilters>) => void;
  onClearFilters: () => void;
  onOpen: (item: ScheduleItem) => void;
  onToggle: (item: ScheduleItem, on: boolean) => unknown;
  onRun: (item: ScheduleItem) => void;
  onEdit: (item: ScheduleItem) => void;
}

const STATE_OPTIONS: { value: SchedulesFilters["status"]; label: string }[] = [
  { value: "active", label: STATUS_LABEL.active },
  { value: "paused", label: STATUS_LABEL.paused },
  { value: "done", label: STATUS_LABEL.done },
  { value: "bot-disabled", label: STATUS_LABEL["bot-disabled"] },
  { value: "scheduler-paused", label: STATUS_LABEL["scheduler-paused"] },
];

const CHIP: Record<ScheduleItem["status"], StatusTone> = { active: "success", paused: "warning", done: "muted", "bot-disabled": "muted", "scheduler-paused": "warning" };

/** The id of a schedule as the address and Copy id write it: `<agent>:<name>`. */
export const scheduleKey = (item: ScheduleItem): string => `${item.bot_id}:${item.id}`;

const stripOf = (item: ScheduleItem) => item.recent_runs.map((run) => ({ id: run.run_id, state: run.status, label: `${RUN_LABEL[run.status]}, ${utcText(run.started_at)}` }));

const whenText = (item: ScheduleItem): string => {
  const zone = zoneOf(item.trigger);
  return zone && !item.trigger_text.includes(`(${zone})`) ? `${item.trigger_text} (${zone})` : item.trigger_text;
};

const lastText = (item: ScheduleItem): string => (item.last_run ? `${RUN_LABEL[item.last_run.status]}, ${utcText(item.last_run.started_at)}` : "Never run");

const COLUMN_CHOICES = [
  { id: "on", label: "On" },
  { id: "name", label: "Name", locked: true },
  { id: "state", label: "State" },
  { id: "bot", label: "Agent" },
  { id: "runs-on", label: "Runs on" },
  { id: "when", label: "When" },
  { id: "next", label: "Next run" },
  { id: "last", label: "Last run" },
  { id: "recent", label: "Latest runs" },
];

function columns(props: SchedulesTableProps): DataColumn<ScheduleItem>[] {
  return [
    {
      id: "on",
      label: "On",
      priority: 1,
      width: 64,
      render: (item) => (
        <RowSwitch label={`${item.name} is on`} checked={item.enabled && item.status !== "done"} disabled={item.status === "done"} onChange={(on) => props.onToggle(item, on)} />
      ),
    },
    {
      id: "name",
      label: "Name",
      priority: 1,
      minWidth: 180,
      primary: true,
      title: (item) => item.name,
      render: (item, cell) => (
        <CellLink tab={cell.tab} label={`Open ${item.name}`} onPress={() => props.onOpen(item)}>
          {item.name}
        </CellLink>
      ),
    },
    { id: "state", label: "State", priority: 1, width: 140, render: (item) => <StatusChip label={STATUS_LABEL[item.status]} tone={CHIP[item.status]} /> },
    { id: "bot", label: "Agent", priority: 2, width: 130, title: (item) => item.bot_name, render: (item) => <CellText>{item.bot_name}</CellText> },
    {
      id: "runs-on",
      label: "Runs on",
      priority: 3,
      width: 170,
      title: (item) => nodeOf(item.on, props.nodes).name || undefined,
      render: (item) => {
        const node = nodeOf(item.on, props.nodes);
        return node.name === "" ? <CellText tone="muted">This main</CellText> : <NodeName name={node.name} state={node.main ? "main" : node.state} />;
      },
    },
    { id: "when", label: "When", priority: 2, width: 220, title: whenText, render: (item) => <CellLine>{whenText(item)}</CellLine> },
    {
      id: "next",
      label: "Next run",
      priority: 1,
      align: "end",
      width: 190,
      title: (item) => (item.status === "paused" ? "Paused" : nextText(item)),
      render: (item) => (
        <CellText number tone={item.next_run_at ? undefined : "muted"}>
          {item.status === "paused" ? "Paused" : nextText(item)}
        </CellText>
      ),
    },
    { id: "last", label: "Last run", priority: 3, width: 190, title: lastText, render: (item) => <CellText tone={item.last_run ? undefined : "muted"}>{lastText(item)}</CellText> },
    { id: "recent", label: "Latest runs", priority: 3, width: 160, render: (item) => <RunStrip runs={stripOf(item)} /> },
  ];
}

const valuesOf = (value: string): string[] => (value === "" || value === "all" ? [] : [value]);

export function SchedulesTable(props: SchedulesTableProps) {
  const { data, ui } = props;
  const choice = useColumnChoice("schedules");
  const all = COLUMN_CHOICES.map((column) => column.id);
  return (
    <Stack gap={2}>
      <ListToolbar
        label="Filter the schedules"
        filters={{
          fields: [
            { id: "bot", label: "Agent", options: data.bots.map((bot) => ({ value: bot.id, label: bot.name })), values: valuesOf(ui.filters.bot ?? "") },
            { id: "state", label: "State", options: STATE_OPTIONS, values: valuesOf(ui.filters.status) },
          ],
          onChange: (field, values) => {
            const value = values.at(-1) ?? "";
            props.onFilter(field === "bot" ? { bot: value === "" ? null : value } : { status: (value || "all") as SchedulesFilters["status"] });
          },
          onClear: props.onClearFilters,
        }}
        count={plural(data.items.length, "schedule")}
        columns={{ items: COLUMN_CHOICES, visible: choice.wanted ?? all, noRoom: choice.noRoom, onToggle: (id) => choice.toggle(id, all), onReset: choice.reset }}
      />
      <DataTable
        label="Schedules"
        columns={columns(props)}
        rows={data.items}
        rowKey={scheduleKey}
        choice={choice}
        empty={props.empty}
        onOpen={props.onOpen}
        openLabel={(item) => `Open ${item.name}`}
        rowMenu={(item) => [
          {
            id: "verbs",
            items: [
              { id: "run", label: ui.running === scheduleKey(item) ? "Running..." : "Run now", icon: "zap", disabled: ui.running !== null || item.status === "bot-disabled" },
              ...(props.compact ? [] : [{ id: "edit", label: "Edit", icon: "edit" as const }]),
            ],
          },
        ]}
        onRowAction={(item, action) => (action === "run" ? props.onRun(item) : props.onEdit(item))}
        copyId={scheduleKey}
        footer={{ total: data.items.length, noun: "schedules" }}
      />
    </Stack>
  );
}

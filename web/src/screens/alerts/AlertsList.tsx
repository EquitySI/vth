import type { Alert } from "../../design/contract/alerts";
import {
  CellLine,
  CellLink,
  CellText,
  DataTable,
  StatusChip,
  useColumnChoice,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { SEVERITY_ICON, SEVERITY_WORD, countMark, timeWords } from "./format";

// The rows of the Alerts list (Spec 30 section 14.9, Spec 16 section 18.34). They are in the list pattern: the dense
// table with the subject (the word Unread beside it while unread, New and x3), severity (icon and word), message
// and time; the subject shows the detail in the other pane and the row's menu opens its page.

export interface AlertsListProps {
  alerts: readonly Alert[];
  /** The alerts that arrived while the list was open. */
  fresh: readonly string[];
  /** The alert whose detail is open beside the list (the other pane). */
  selected: string | null;
  /** The last list of a connection that is down: drawn quiet. */
  dimmed: boolean;
  /** Open its page (the row's menu): marks it read and opens its link as a tab. */
  onOpen: (id: string) => void;
  /** The subject: shows the detail in the other pane and marks it read. */
  onSelect: (id: string) => void;
}

const SEVERITY_STATUS: Record<Alert["severity"], StatusTone> = { info: "info", warning: "warning", critical: "danger" };

/** The table's columns, for the column chooser of the toolbar. */
export const ALERT_COLUMNS = [
  { id: "subject", label: "Subject", locked: true },
  { id: "severity", label: "Severity" },
  { id: "message", label: "Message" },
  { id: "time", label: "Time" },
];

function columnsOf(now: Date, fresh: readonly string[], onSelect: (id: string) => void, dimmed: boolean): DataColumn<Alert>[] {
  return [
    {
      id: "subject",
      label: "Subject",
      priority: 1,
      minWidth: 220,
      primary: true,
      title: (alert) => `${alert.subject}${alert.read ? "" : " (unread)"}`,
      render: (alert, cell) => (
        <CellLine>
          <CellLink tab={cell.tab} label={`Show the details of ${alert.subject}`} onPress={() => onSelect(alert.id)}>
            {alert.subject}
          </CellLink>
          {alert.read ? null : <StatusChip label="Unread" tone="info" icon="circle" />}
          {fresh.includes(alert.id) ? <StatusChip label="New" tone="info" icon="sparkles" /> : null}
          {countMark(alert) ? <CellText tone="muted">{countMark(alert)}</CellText> : null}
        </CellLine>
      ),
    },
    {
      id: "severity",
      label: "Severity",
      priority: 1,
      width: 118,
      render: (alert) => <StatusChip label={SEVERITY_WORD[alert.severity]} tone={dimmed ? "muted" : SEVERITY_STATUS[alert.severity]} icon={SEVERITY_ICON[alert.severity]} />,
    },
    {
      id: "message",
      label: "Message",
      priority: 2,
      minWidth: 220,
      title: (alert) => alert.message,
      render: (alert) => (
        <CellText tone={alert.read || dimmed ? "muted" : undefined} strong={!alert.read && !dimmed}>
          {alert.message}
        </CellText>
      ),
    },
    {
      id: "time",
      label: "Time",
      align: "end",
      priority: 1,
      width: 160,
      title: (alert) => timeWords(alert, now).exact,
      render: (alert) => <CellText tone="muted">{timeWords(alert, now).text}</CellText>,
    },
  ];
}

/** The list pattern: the dense table, the subject opens the detail in the other pane, the row's menu opens its page. */
export function AlertsList({ alerts, fresh, selected, dimmed, onOpen, onSelect }: AlertsListProps) {
  const now = useNow();
  const choice = useColumnChoice("alerts");
  return (
    <DataTable
      label="Alerts"
      columns={columnsOf(now, fresh, onSelect, dimmed)}
      rows={alerts}
      rowKey={(alert) => alert.id}
      choice={choice}
      current={selected}
      fresh={(alert) => fresh.includes(alert.id)}
      onOpen={(alert) => onSelect(alert.id)}
      openLabel={(alert) => `Show the details of ${alert.subject}`}
      rowMenu={() => [{ id: "verbs", items: [{ id: "page", label: "Open its page", icon: "arrowRight" }] }]}
      onRowAction={(alert) => onOpen(alert.id)}
      copyId={(alert) => alert.id}
      footer={{ total: alerts.length, noun: "alerts" }}
    />
  );
}

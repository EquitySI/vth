import type { Alert } from "../../design/contract/alerts";
import {
  Badge,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  FeedList,
  StatusChip,
  Text,
  TimeAgo,
  useColumnChoice,
  useDevice,
  type DataColumn,
  type FeedItem,
  type StatusTone,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { OPEN_ON_PC, addressOf, opensWords } from "./addresses";
import { SEVERITY_ICON, SEVERITY_TONE, SEVERITY_WORD, countMark, needsYou, timeWords } from "./format";

// The rows of the Alerts list (Spec 30 section 14.9, Spec 16 section 18.34). The PC reads them in the list pattern: the
// dense table with the subject (the word Unread beside it while unread, New and x3), severity (icon and word), message
// and time; the subject shows the detail in the other pane and the row's menu opens its page. The app reads them as a
// feed: a card per alert on a phone, one wide list on a tablet (the feed asks its own width).

export interface AlertsListProps {
  alerts: readonly Alert[];
  /** The alerts that arrived while the list was open. */
  fresh: readonly string[];
  /** The alert whose detail is open beside the list (the PC's other pane, a tablet). */
  selected: string | null;
  /** The last list of a connection that is down: drawn quiet. */
  dimmed: boolean;
  /** A tap on a phone's row: marks it read and opens its link. */
  onPress: (id: string) => void;
  /** Open its page (a PC row's menu): marks it read and opens its link as a tab. */
  onOpen: (id: string) => void;
  /** A tablet's tap or the PC's subject: shows the detail (on the PC, in the other pane) and marks it read. */
  onSelect: (id: string) => void;
}

/** The severity as a word with its icon (the feed draws the icon at the start of the card instead). */
function SeverityBadge({ alert, icon = false }: { alert: Alert; icon?: boolean }) {
  return <Badge label={SEVERITY_WORD[alert.severity]} tone={SEVERITY_TONE[alert.severity]} {...(icon ? { icon: SEVERITY_ICON[alert.severity] } : {})} />;
}

export function AlertsList(props: AlertsListProps) {
  const { platform } = useDevice();
  return platform === "pc" ? <AlertsTable {...props} /> : <AlertsFeed {...props} />;
}

function AlertsFeed({ alerts, fresh, selected, dimmed, onPress, onSelect }: AlertsListProps) {
  const now = useNow();
  const { widthClass } = useDevice();
  const tablet = widthClass !== "phone";
  const items: FeedItem[] = alerts.map((alert) => {
    const time = timeWords(alert, now);
    const opens = opensWords(alert.link, "app");
    const mark = countMark(alert);
    return {
      id: alert.id,
      unread: !alert.read,
      ...(needsYou(alert) ? { tone: "danger" as const } : {}),
      highlight: fresh.includes(alert.id),
      selected: tablet && selected === alert.id,
      icon: SEVERITY_ICON[alert.severity],
      title: <Text>{alert.subject}</Text>,
      badges: (
        <>
          <SeverityBadge alert={alert} />
          {mark ? <Badge label={mark} tone="muted" quiet /> : null}
          {fresh.includes(alert.id) ? <Badge label="New" tone="info" /> : null}
        </>
      ),
      text: <Text>{alert.message}</Text>,
      meta: (
        <>
          <TimeAgo iso={alert.time} text={time.text} exact={time.exact} />
          {!tablet && addressOf(alert.link, "app") === null ? <Text size="sm" tone="muted">{OPEN_ON_PC}</Text> : null}
        </>
      ),
      onPress: () => (tablet ? onSelect(alert.id) : onPress(alert.id)),
      hint: tablet ? "Shows the details" : (opens ?? "Marks it read"),
    };
  });
  return <FeedList label="Alerts" items={items} dimmed={dimmed} />;
}

const SEVERITY_STATUS: Record<Alert["severity"], StatusTone> = { info: "info", warning: "warning", critical: "danger" };

/** The PC table's columns, for the column chooser of the toolbar. */
export const ALERT_COLUMNS = [
  { id: "subject", label: "Subject", locked: true },
  { id: "severity", label: "Severity" },
  { id: "message", label: "Message" },
  { id: "time", label: "Time" },
];

function columnsOf(now: Date, fresh: readonly string[], onSelect: (id: string) => void): DataColumn<Alert>[] {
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
      render: (alert) => <StatusChip label={SEVERITY_WORD[alert.severity]} tone={SEVERITY_STATUS[alert.severity]} icon={SEVERITY_ICON[alert.severity]} />,
    },
    {
      id: "message",
      label: "Message",
      priority: 2,
      minWidth: 220,
      title: (alert) => alert.message,
      render: (alert) => (
        <CellText tone={alert.read ? "muted" : undefined} strong={!alert.read}>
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

/** The PC's list pattern: the dense table, the subject opens the detail in the other pane, the row's menu opens its page. */
function AlertsTable({ alerts, fresh, selected, onOpen, onSelect }: AlertsListProps) {
  const now = useNow();
  const choice = useColumnChoice("alerts");
  return (
    <DataTable
      label="Alerts"
      columns={columnsOf(now, fresh, onSelect)}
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

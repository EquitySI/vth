import type { Alert } from "../../design/contract/alerts";
import { Badge, Button, FeedList, Stack, Table, Text, TimeAgo, useDevice, type Column, type FeedItem } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { OPEN_ON_PC, addressOf, opensWords } from "./addresses";
import { SEVERITY_ICON, SEVERITY_TONE, SEVERITY_WORD, countMark, needsYou, timeWords } from "./format";

// The rows of the Alerts list (Spec 30 section 14.9, Spec 16 section 18.34). The PC reads them as a table: severity
// (icon and word), time, subject and message, unread rows in bold, Open on each row. The app reads them as a feed:
// a card per alert on a phone, one wide list on a tablet (the feed asks its own width).

export interface AlertsListProps {
  alerts: readonly Alert[];
  /** The alerts that arrived while the list was open. */
  fresh: readonly string[];
  /** The alert whose detail is open beside the list (a tablet). */
  selected: string | null;
  /** The last list of a connection that is down: drawn quiet. */
  dimmed: boolean;
  /** A tap on a phone's row: marks it read and opens its link. */
  onPress: (id: string) => void;
  /** Open on a PC row: marks it read and opens its link as a tab. */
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

function AlertsTable({ alerts, fresh, onOpen, onSelect }: AlertsListProps) {
  const now = useNow();
  const columns: Column<Alert>[] = [
    {
      key: "severity",
      header: "Severity",
      // Unread rows are bold, and say so in a word: weight alone is not a state.
      cell: (alert) => (
        <Stack gap={1} align="start">
          <SeverityBadge alert={alert} icon />
          {alert.read ? null : <Badge label="Unread" tone="info" dot quiet />}
        </Stack>
      ),
    },
    {
      key: "time",
      header: "Time",
      cell: (alert) => {
        const time = timeWords(alert, now);
        return (
          <Text size="sm" tone="muted" nowrap>
            <TimeAgo iso={alert.time} text={time.text} exact={time.exact} />
          </Text>
        );
      },
    },
    {
      key: "subject",
      header: "Subject",
      primary: true,
      cell: (alert) => (
        <Stack direction="row" gap={2} align="baseline" wrap>
          <Text weight={alert.read ? "regular" : "bold"}>{alert.subject}</Text>
          {countMark(alert) ? <Text size="sm" tone="muted">{countMark(alert)}</Text> : null}
        </Stack>
      ),
    },
    {
      key: "message",
      header: "Message",
      cell: (alert) => <Text weight={alert.read ? "regular" : "bold"}>{alert.message}</Text>,
    },
    {
      key: "open",
      header: "Open",
      cell: (alert) => (
        <Button size="sm" variant="secondary" label="Open" context={alert.subject} onPress={() => onOpen(alert.id)} />
      ),
    },
  ];
  return (
    <Table
      label="Alerts"
      columns={columns}
      rows={alerts}
      rowKey={(alert) => alert.id}
      dense
      highlight={(alert) => fresh.includes(alert.id)}
      onOpen={(alert) => onSelect(alert.id)}
      openLabel={() => "Shows the details"}
    />
  );
}

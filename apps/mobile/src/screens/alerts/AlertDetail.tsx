import type { Alert } from "../../design/contract/alerts";
import { Badge, Button, KeyValue, Screen, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { OPEN_ON_PC, addressOf } from "./addresses";
import { SEVERITY_TONE, SEVERITY_WORD, countMark, detailLines, localTime } from "./format";
import { formatAgo } from "../shared/format";

// One alert in full (Spec 30 section 14.9, Spec 16 section 18.34): its message, its time, its `details` as label and
// value lines, and Open for its link. A tablet shows it beside the list; the PC shows it in the other pane.

export interface AlertDetailProps {
  alert: Alert;
  /** The alert's link opens on this platform: PC (any address) or app (the four routes). */
  platform: "pc" | "app";
  /** The last alert of a connection that is down: the text is quiet. */
  dimmed?: boolean | undefined;
  onOpen: () => void;
}

export function AlertDetail({ alert, platform, dimmed = false, onOpen }: AlertDetailProps) {
  const now = useNow();
  const mark = countMark(alert);
  const opens = addressOf(alert.link, platform) !== null;
  const tone = dimmed ? "muted" : "default";
  return (
    <Screen title={alert.subject} large subtitle={`${SEVERITY_WORD[alert.severity]} alert ${alert.id}`}>
      <Stack gap={4}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label={SEVERITY_WORD[alert.severity]} tone={SEVERITY_TONE[alert.severity]} />
          {mark ? <Badge label={mark} tone="muted" quiet /> : null}
          {alert.read ? <Badge label="Read" tone="muted" quiet /> : <Badge label="Unread" tone="info" dot quiet />}
        </Stack>
        <Text tone={tone}>{alert.message}</Text>
        <KeyValue
          columns={1}
          items={[
            { label: "Time", value: `${localTime(alert.time)} (${formatAgo(alert.time, now)})` },
            ...(mark ? [{ label: "Events", value: String(alert.count) }] : []),
            ...detailLines(alert),
          ]}
        />
        {opens ? (
          <Stack direction="row" gap={2}>
            <Button label="Open" icon="arrowRight" variant="primary" context={alert.subject} onPress={onOpen} />
          </Stack>
        ) : (
          <Text tone="muted">{OPEN_ON_PC}</Text>
        )}
      </Stack>
    </Screen>
  );
}

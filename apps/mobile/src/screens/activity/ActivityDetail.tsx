import type { ActivityItem } from "../../design/contract/activity";
import { Badge, Button, Card, KeyValue, Notice, Screen, Stack, Text } from "../../design/primitives";
import { OPEN_ON_PC } from "../../features/alerts/links";
import { usePlaceName } from "../app-shell/places";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { needsYou, opensOf, whoOf, wordsOf } from "./activity";
import { factsOf, localTime } from "./facts";

// One thing that happened, in full: what it is, when, its facts, and the one place it leads to: the chat an answer is given in,
// the live account or the schedule. What only the PC can open says so.

export interface ActivityDetailProps {
  item: ActivityItem;
  /** Why it was not marked as read; the list beside it says it too. */
  refusal?: { title: string; text: string } | null | undefined;
  /** Left out when the list is beside it. */
  onBack?: (() => void) | undefined;
  onOpen: (address: string) => void;
}

export function ActivityDetail({ item, refusal, onBack, onOpen }: ActivityDetailProps) {
  const now = useNow();
  const placeName = usePlaceName();
  const words = wordsOf(item);
  const opens = opensOf(item);
  const who = whoOf(item);
  return (
    <Screen title={words.title} large back={onBack ? { label: placeName("activity"), onPress: onBack } : undefined} status={{ tone: words.tone, label: words.word }} subtitle={formatAgo(item.at, now)}>
      <Stack gap={4}>
        {refusal && onBack ? (
          <Notice tone="danger" title={refusal.title}>
            {refusal.text}
          </Notice>
        ) : null}
        {needsYou(item) ? (
          <Stack direction="row">
            <Badge label="Needs you" tone="warning" icon="alert" />
          </Stack>
        ) : null}
        {words.text === null ? null : <Text>{words.text}</Text>}
        {opens ? (
          <Stack direction="row">
            <Button variant="primary" icon={item.type === "agent" ? "message" : "arrowRight"} label={opens.label} onPress={() => onOpen(opens.address)} />
          </Stack>
        ) : (
          <Text tone="muted">{OPEN_ON_PC}</Text>
        )}
        <Card title="Details" headingLevel={2}>
          <KeyValue
            columns={1}
            items={[
              { label: "Time", value: localTime(item.at) },
              ...(who === null ? [] : [{ label: "Agent", value: who }]),
              ...(item.count > 1 ? [{ label: "Events", value: String(item.count) }] : []),
              ...(item.type === "alert" ? factsOf(item) : []),
            ]}
          />
        </Card>
      </Stack>
    </Screen>
  );
}

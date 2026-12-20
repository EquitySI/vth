import { Badge, Button, Card, RowList, Stack, Text, type RowItem } from "../../design/primitives";
import type { QuickAction } from "../research-home/parts";
import type { AttentionItem } from "./attention";

// Home's Needs attention card and its quick actions. The Open link, the two columns and the Updated line are the
// Research summary's (`research-home/parts.tsx`), so the summary pages say these the same way.

/** What needs a person first, each row with its one action. Nothing is drawn when nothing needs it. */
export function AttentionCard({ items, onOpen }: { items: readonly AttentionItem[]; onOpen: (address: string) => void }) {
  if (items.length === 0) {
    return null;
  }
  return (
    <Card title="Needs attention" tone="warning" actions={<Badge label={String(items.length)} tone="warning" quiet />}>
      <RowList
        label="Needs attention"
        items={items.map(
          (item): RowItem => ({
            id: item.id,
            primary: (
              <Stack direction="row" gap={2} align="center" wrap>
                <Badge label={item.word} tone={item.tone} icon={item.icon} />
                <Text weight="medium" variant="mono">
                  {item.title}
                </Text>
              </Stack>
            ),
            secondary: item.detail,
            action: <Button size="sm" variant="secondary" label={item.action.label} context={item.title} onPress={() => onOpen(item.action.address)} />,
            actionAt: "end",
          }),
        )}
      />
    </Card>
  );
}

/** The few things most often started from Home. */
export const QUICK_ACTIONS: readonly QuickAction[] = [
  { label: "New alpha", icon: "plus", address: "/research/alphas/new" },
  { label: "New backtest", icon: "layers", address: "/research/runs/book" },
  { label: "Download data", icon: "download", address: "/research/datasets/download" },
  { label: "New chat", icon: "message", address: "/chat" },
];

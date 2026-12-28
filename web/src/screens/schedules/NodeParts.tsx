import { useState } from "react";
import type { ScheduleItem } from "../../design/contract/schedules";
import { Badge, Button, CopyCode, Notice, Stack, Text } from "../../design/primitives";
import { copyText } from "../../design/primitives/clipboard";
import { WorkerStateChip } from "../workers/parts";
import { nodeNotice, type NodeView, type ScheduleNodes } from "./node";

// The node of one schedule on its page: the Runs on fact of the settings card, a link to the worker's page (or the
// main's) with its state, and the notice at the top when the worker does not take its runs now.

export function NodeFact({ node, onOpen }: { node: NodeView; onOpen: (id: string) => void }) {
  if (node.main && node.name === "") {
    return "This main";
  }
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Button variant="link" label={node.name} context={node.main ? "the main's page" : "worker page"} onPress={() => onOpen(node.id)} />
      {node.main ? <Badge label="Main" tone="accent" icon="server" /> : node.state ? <WorkerStateChip state={node.state} /> : null}
    </Stack>
  );
}

export function NodeNotice({ item, nodes }: { item: Pick<ScheduleItem, "on">; nodes: ScheduleNodes | null }) {
  const [copied, setCopied] = useState(false);
  const notice = nodeNotice(item, nodes);
  if (!notice) {
    return null;
  }
  const command = notice.console;
  return (
    <Notice tone="warning" icon="wifiOff" title={notice.title}>
      {command ? (
        <Stack gap={2}>
          <Text size="sm">{`At ${notice.name}'s own console, start it with:`}</Text>
          <CopyCode label={`Command for ${notice.name}'s console`} value={command} copied={copied} onCopy={() => void copyText(command).then(setCopied)} />
        </Stack>
      ) : (
        <Text size="sm">Each run at its time is skipped with the worker's reason; it is never moved to another machine. It runs again once the worker is back.</Text>
      )}
    </Notice>
  );
}

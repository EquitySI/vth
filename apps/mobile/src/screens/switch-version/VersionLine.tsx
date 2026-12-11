import type { AccountStrategy } from "../../design/contract/strategies";
import { Badge, Button, Stack, Text } from "../../design/primitives";
import { activeText, pendingText } from "./versions";

/** The version an account runs, in one line: the version, "Refit due", and a change that waits for its bar. */
export function VersionLine({ strategy, onOpen }: { strategy: AccountStrategy | null; onOpen?: (() => void) | undefined }) {
  const pending = pendingText(strategy);
  const active = strategy?.active ?? null;
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      {active && onOpen ? (
        <Button variant="link" label={activeText(strategy)} context="open the strategy" onPress={onOpen} />
      ) : active ? (
        <Text variant="mono" size="sm" weight="medium">{activeText(strategy)}</Text>
      ) : (
        <Text size="sm" tone="muted">{activeText(strategy)}</Text>
      )}
      {active?.due ? <Badge label="Refit due" tone="warning" icon="clock" /> : null}
      {pending ? <Badge label={pending} tone="info" icon="clock" /> : null}
    </Stack>
  );
}

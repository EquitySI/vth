import type { ProfileRow } from "../../design/contract/profiles";
import { Button, DiffTable, Heading, Spacer, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { SLIPPAGE_SOURCE, differences } from "./rules";

// The picked profiles side by side. Only the rules that differ are marked; the others stay, muted, so the
// person sees what the profiles share as well.

export interface CompareSheetProps {
  rows: readonly ProfileRow[];
  onOpen: (id: string) => void;
  onClear: () => void;
}

export function CompareSheet({ rows, onOpen, onClear }: CompareSheetProps) {
  const table = differences(rows);
  const differ = table.filter((row) => row.differs).length;
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="center">
        <Heading level={2}>Differences</Heading>
        <Spacer />
        <Button label="Clear picks" variant="ghost" size="sm" onPress={onClear} />
      </Stack>
      <Text size="sm" tone="muted">
        {differ === 0 ? `All ${table.length} rules are the same.` : `${plural(differ, "rule")} of ${table.length} differ, marked ≠. A name opens its rules.`}
      </Text>
      <DiffTable label="Compared profiles" columns={rows.map((row) => row.id)} rows={table} onOpen={onOpen} />
      <Text size="sm" tone="muted">{`The round trip counts two taker fees and ${SLIPPAGE_SOURCE}, on each side.`}</Text>
    </Stack>
  );
}

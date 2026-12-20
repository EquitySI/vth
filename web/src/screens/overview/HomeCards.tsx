import type { ScreenState } from "../../design/contract/common";
import type { RecentRun } from "../../design/contract/overview";
import { Badge, Button, RowList, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { ResultLine } from "../runs/metricColumns";
import { CardFrame } from "./CardFrame";
import { runState } from "./format";
import { RECENT_LIMIT } from "./overview";

// The short rows of latest runs that Home shows (the accounts' card is in Cards.tsx).

/** The latest runs as short rows, each with its metrics line as `runs list` answers it; a run that came in while the
 * screen was open says New. */
export function HomeRunsCard({
  state,
  onRetry,
  onOpen,
  updated,
  fresh = [],
}: {
  state: ScreenState<RecentRun[]>;
  onRetry: () => void;
  onOpen: (address: string) => void;
  updated?: boolean | undefined;
  fresh?: readonly string[] | undefined;
}) {
  const now = useNow();
  return (
    <CardFrame
      title="Latest runs"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={<Button label="All runs" variant="ghost" size="sm" icon="arrowRight" onPress={() => onOpen("/research/runs")} />}
      empty={<Text tone="muted">No runs yet. Start a backtest from Alpha Studio.</Text>}
    >
      {(runs) => (
        <RowList
          label="Latest runs"
          items={runs.slice(0, RECENT_LIMIT).map((run) => ({
            id: run.id,
            primary: (
              <Stack direction="row" gap={2} align="center" wrap>
                <Text variant="mono" weight="medium">{run.id}</Text>
                <Badge label={runState(run.state).label} tone={runState(run.state).tone} dot />
                {fresh.includes(run.id) ? <Badge label="New" tone="info" /> : null}
              </Stack>
            ),
            secondary: `${run.alpha}, ${formatAgo(run.created, now)}`,
            onPress: () => onOpen(`/research/runs/${encodeURIComponent(run.id)}`),
            openLabel: `Open run ${run.id}`,
            below: run.total_return === null && run.state !== "succeeded" ? undefined : <ResultLine label={`Result of ${run.id}`} metrics={{ ...run }} />,
          }))}
        />
      )}
    </CardFrame>
  );
}

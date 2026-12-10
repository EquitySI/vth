import type { ResearchApi } from "../../api/research";
import type { SymbolStats } from "../../api/types";
import { Card, KeyValue, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { ErrorText } from "../alphas/parts";
import { nowIso } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { EMPTY, formatCount, formatDate, formatDuration, formatPercent, formatRatio } from "../shared/format";

// What `data stats` says about the symbol shown: it scans the file, so it can take 30 s, and it loads apart from the
// rows. The statistics are the engine's: the app only shows them (Spec 30 section 5).

export interface StatsCardProps {
  api: ResearchApi;
  id: string;
  symbol: string;
}

const price = (value: number | null) => (value === null ? EMPTY : new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value));

function rowsOf(stats: SymbolStats) {
  return [
    { label: "Rows", value: formatCount(stats.rows) },
    { label: "Period", value: `${formatDate(stats.start)} to ${formatDate(stats.end)}` },
    { label: "First and last close", value: `${price(stats.first_close)} to ${price(stats.last_close)}` },
    { label: "Lowest and highest close", value: `${price(stats.min_close)} to ${price(stats.max_close)}` },
    { label: "Total return", value: formatPercent(stats.total_return, { sign: true }) },
    { label: "Max drawdown", value: formatPercent(stats.max_drawdown) },
    { label: "Volatility per bar", value: formatRatio(stats.volatility_per_bar) },
    { label: "Mean volume", value: price(stats.mean_volume) },
    { label: "Bars with no volume", value: formatCount(stats.zero_volume_bars) },
    { label: "Gaps", value: `${formatCount(stats.gaps)}, the largest ${formatDuration(stats.largest_gap_seconds * 1000)}` },
  ];
}

export function StatsCard({ api, id, symbol }: StatsCardProps) {
  const resource = useResource((signal) => api.stats(id, signal), { now: nowIso });
  const { state } = resource;
  const own = state.data?.per_symbol.find((stats) => stats.symbol === symbol) ?? state.data?.per_symbol[0] ?? null;
  return (
    <Card title="Statistics" actions={own ? <Text size="sm" tone="muted">{own.symbol}</Text> : undefined}>
      {state.status === "loading" ? (
        <Stack gap={2}>
          <Skeleton label="Loading the statistics" shape="detail" rows={5} slow={state.slow} />
          <Text size="sm" tone="muted">It reads the whole file, so it can take up to 30 s.</Text>
        </Stack>
      ) : !state.data ? (
        <Notice tone="danger" title="The statistics did not load" action={{ label: "Try again", onPress: resource.retry }}>
          <ErrorText error={state.error} />
        </Notice>
      ) : own === null ? (
        <Text tone="muted">The dataset has no per-symbol statistics.</Text>
      ) : (
        <KeyValue columns={1} items={rowsOf(own)} />
      )}
    </Card>
  );
}

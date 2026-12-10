import { useState } from "react";
import type { ResearchApi } from "../../api/research";
import type { DatasetShow } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Card, EmptyState, KeyValue, Notice, Screen, Segmented, Skeleton, Spinner, Stack, Text, useDevice } from "../../design/primitives";
import { ErrorText } from "../alphas/parts";
import { OnPcNote } from "../universe-shared/OnPcNote";
import { formatBytes, formatRange } from "../datasets/format";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDateTime } from "../shared/format";
import { PreviewPane } from "./PreviewPane";
import { StatsCard } from "./StatsCard";

// S-13 on the phone and tablet (Spec 16 section 18.13): the facts of one dataset, then its rows as a table or the chart
// of one symbol, and the statistics of that symbol. SQL, filters, paging, download, update and delete are the PC's.

export interface DatasetDetailViewProps {
  api: ResearchApi;
  id: string;
  state: ScreenState<DatasetShow>;
  onClose: () => void;
  onRetry: () => void;
}

export function DatasetDetailView(props: DatasetDetailViewProps) {
  const { id, state, onClose, onRetry } = props;
  const { widthClass } = useDevice();
  const back = widthClass === "phone" ? { label: "Datasets", onPress: onClose } : undefined;
  if (state.status === "loading") {
    return (
      <Screen title={id} large back={back} subtitle="Loading the dataset">
        <Skeleton label="Loading the dataset" shape="detail" rows={5} slow={state.slow} />
        <Skeleton label="Loading the rows" shape="grouped" rows={6} />
      </Screen>
    );
  }
  if (!state.data) {
    const gone = state.error?.code === "DATA_ERROR" && !state.error.retryable;
    return (
      <Screen title={id} large back={back}>
        {gone ? (
          <EmptyState icon="database" title="This dataset no longer exists" action={{ label: "Back to Datasets", onPress: onClose, variant: "secondary" }}>
            <Text tone="muted">{state.error?.message ?? `dataset ${id} not found`}</Text>
          </EmptyState>
        ) : (
          <Notice tone="danger" title="The dataset did not load" action={{ label: "Try again", onPress: onRetry }}>
            <ErrorText error={state.error} />
          </Notice>
        )}
      </Screen>
    );
  }
  return <Ready {...props} data={state.data} back={back} />;
}

function Ready({ api, state, data, back, onRetry }: DatasetDetailViewProps & { data: DatasetShow; back: { label: string; onPress: () => void } | undefined }) {
  const now = useNow();
  const [view, setView] = useState<"table" | "chart">("table");
  const [symbol, setSymbol] = useState<string>(data.symbols[0] ?? "");
  const updating = state.stale && !state.error;
  return (
    <Screen
      title={data.id}
      large
      back={back}
      subtitle={`${data.interval ?? "No bar size"} · ${formatCount(data.rows)} rows · ${formatRange(data.start, data.end)} · ${formatBytes(data.size_bytes)} on disk`}
      status={!data.valid ? { tone: "danger", label: "Invalid" } : data.live ? { tone: "info", label: "Live" } : undefined}
      aside={updating ? <Spinner label="Updating the dataset" /> : undefined}
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The dataset could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {`${state.error.message} Showing the dataset from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      {data.valid ? null : (
        <Notice tone="danger" title={`This dataset is invalid: ${data.problems.length} ${data.problems.length === 1 ? "problem" : "problems"} found`}>
          <Stack gap={1}>
            {data.problems.map((problem) => (
              <Text key={problem} size="sm">{problem}</Text>
            ))}
          </Stack>
        </Notice>
      )}
      <Card title="Facts" actions={data.live ? <Badge label="Live" tone="info" dot /> : undefined}>
        <KeyValue
          columns={1}
          items={[
            { label: "Source", value: data.source ?? "-" },
            { label: "Market", value: data.market ?? "-" },
            { label: "Symbols", value: formatCount(data.symbols.length) },
            { label: "Columns", value: data.columns.map((column) => column.name).join(", ") },
            { label: "Modified", value: formatDateTime(data.modified) },
            { label: "Fingerprint", value: data.fingerprint, mono: true },
          ]}
        />
      </Card>
      <Stack direction="row">
        <Segmented
          label="How to look at the rows"
          value={view}
          options={[
            { value: "table", label: "Table" },
            { value: "chart", label: "Chart" },
          ]}
          onChange={(value) => setView(value === "chart" ? "chart" : "table")}
        />
      </Stack>
      <PreviewPane key={symbol} api={api} id={data.id} symbols={data.symbols} symbol={symbol} view={view} onSymbol={setSymbol} />
      <StatsCard key={`stats-${data.id}`} api={api} id={data.id} symbol={symbol} />
      <OnPcNote>Filters, SQL queries, paging through every row, and downloading, updating and deleting data are on the PC.</OnPcNote>
    </Screen>
  );
}

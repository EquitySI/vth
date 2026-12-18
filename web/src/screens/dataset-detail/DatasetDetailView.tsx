import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { SqlLimits } from "../../design/contract/datasets";
import { Badge, Button, EmptyState, Notice, Panes, ProgressBar, Screen, Segmented, Skeleton, Stack, Text, useDevice } from "../../design/primitives";
import { formatBytes, formatMegabytes, formatRange, heldText, missingOf } from "../datasets/format";
import { formatCount } from "../shared/format";
import { datasetTitle } from "./format";
import { chartSymbol, type ExploreAddress, type View } from "./address";
import { ChartPane, type BarsState } from "./ChartPane";
import { ChartView } from "./ChartView";
import { ExploreBar } from "./ExploreBar";
import { FactsPanel, type StatsState } from "./FactsPanel";
import { FilterPane, type RowsState } from "./FilterPane";
import type { FilterDraft } from "./filters";
import { editorText, type DatasetPage, type ExploreModel } from "./model";
import { NotDownloaded } from "./NotDownloaded";
import { exampleQueries, STARTER_QUERY } from "./sql";
import { SqlPane, type SqlState } from "./SqlPane";

// S-13: one dataset, its rows first (Spec 16 section 18.13): a table of them, the chart of one symbol's bars,
// or, on the PC, a read-only SQL query. What is known about the file is beside them on the PC and under them
// in the app. A dataset that is not downloaded yet has a Download and no views.

export interface DetailHandlers {
  onList: () => void;
  onRetry: () => void;
  onDismiss: () => void;
  onView: (view: View) => void;
  onChartSymbol: (symbol: string) => void;
  onChartPeriod: (from: string | null, to: string | null) => void;
  onRetryBars: () => void;
  onFacts: (hidden: boolean) => void;
  onColumns: (columns: string[]) => void;
  onSymbols: (symbols: string[]) => void;
  onPeriod: (from: string | null, to: string | null) => void;
  onPeriodText: (which: "from" | "to", text: string) => void;
  onDraft: (draft: FilterDraft) => void;
  onAddFilter: () => void;
  onRemoveFilter: (index: number) => void;
  onUnsort: () => void;
  onClearFilters: () => void;
  onSort: (column: string) => void;
  onPage: (page: number) => void;
  onRetryRows: () => void;
  onType: (text: string) => void;
  onRun: () => void;
  onCancelSql: () => void;
  onRefresh: () => unknown;
  onDownload: () => void;
  onSymbolList: (market: string) => void;
  onDelete: () => void;
  onCancel: () => unknown;
  onStatsSymbol: (symbol: string) => void;
  onRetryStats: () => void;
}

export interface DatasetDetailViewProps extends DetailHandlers {
  /** The id of the address: the title while the dataset loads. */
  id: string;
  state: ScreenState<DatasetPage>;
  /** The view shown and its inputs, from the address. */
  view: ExploreAddress;
  /** The view the address asks for: SQL is shown on the PC only. */
  asked?: View | undefined;
  model: ExploreModel;
  rows: RowsState;
  sql: SqlState;
  /** The limits of a query, from the settings. */
  limits: SqlLimits | null;
  bars: BarsState;
  stats: StatsState;
  /** The candle read before anyone points, as a share along the chart (the gallery). */
  point?: number | undefined;
  /** An open dialog: Delete data. */
  dialog?: ReactNode | undefined;
}

export function DatasetDetailView(props: DatasetDetailViewProps) {
  const { id, state, view, model } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const back = { label: "Datasets", onPress: props.onList };

  if (state.status === "loading") {
    return (
      <Screen title={id} large back={back}>
        <Skeleton label="Loading the dataset" slow={state.slow} shape="detail" rows={4} />
        <Skeleton label="Loading the rows" shape="table" rows={8} />
      </Screen>
    );
  }
  if (state.status === "error" || !state.data) {
    const missing = state.error?.code === "DATA_ERROR" && !state.error.retryable;
    return (
      <Screen title={id} large back={back}>
        {missing ? (
          <EmptyState icon="database" title="This dataset no longer exists" action={{ label: "Back to Datasets", onPress: props.onList, variant: "secondary" }}>
            <Text tone="muted">{state.error?.message ?? `dataset ${id} not found`}</Text>
          </EmptyState>
        ) : (
          <Notice tone="danger" title="The dataset did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The server did not answer."}
          </Notice>
        )}
      </Screen>
    );
  }
  if (!state.data.dataset) {
    return (
      <>
        <NotDownloaded row={state.data.row} onList={props.onList} onDownload={props.onDownload} onSymbolList={props.onSymbolList} onCancel={props.onCancel} />
        {pc ? props.dialog : null}
      </>
    );
  }

  const { dataset, job } = state.data;
  const subtitle = [
    datasetTitle(dataset),
    ...(dataset.kind === "market" ? [`${heldText(dataset)} symbols`] : []),
    `${formatCount(dataset.rows)} rows`,
    formatRange(dataset.start, dataset.end),
    `${formatBytes(dataset.size_bytes)} on disk`,
    `${formatMegabytes(dataset.memory_bytes)} in memory${dataset.cached ? ", held now" : ""}`,
  ].join(" · ");
  const countText = !pc
    ? null
    : view.view === "table"
      ? props.rows.result
        ? `${formatCount(props.rows.result.total)} ${props.rows.result.total === 1 ? "row" : "rows"}`
        : null
      : view.view === "chart"
        ? props.bars.data
          ? `${formatCount(props.bars.data.rows)} ${props.bars.data.rows === 1 ? "bar" : "bars"}`
          : null
        : props.sql.result
          ? `${formatCount(props.sql.result.rows.length)} ${props.sql.result.rows.length === 1 ? "row" : "rows"}${props.sql.result.more ? " on this page" : ""}`
          : null;
  const pane =
    view.view === "chart" && pc ? (
      <ChartView
        columns={dataset.columns}
        symbols={dataset.symbols}
        picked={view.symbols}
        symbol={chartSymbol(view, dataset.symbols)}
        from={view.from}
        to={view.to}
        bars={props.bars}
        onSymbol={props.onChartSymbol}
        onClearPeriod={() => props.onChartPeriod(null, null)}
        onRetry={props.onRetryBars}
        point={props.point}
      />
    ) : view.view === "chart" ? (
      <ChartPane
        columns={dataset.columns}
        symbols={dataset.symbols}
        symbol={chartSymbol(view, dataset.symbols)}
        from={view.from}
        to={view.to}
        end={dataset.end}
        bars={props.bars}
        onSymbol={props.onChartSymbol}
        onPeriod={props.onChartPeriod}
        onRetry={props.onRetryBars}
        point={props.point}
      />
    ) : view.view === "sql" ? (
      <SqlPane
        columns={dataset.columns}
        limits={props.limits}
        text={editorText(model, view.sql, STARTER_QUERY)}
        page={view.page}
        state={props.sql}
        examples={exampleQueries(dataset.columns, dataset.symbols)}
        onType={props.onType}
        onRun={props.onRun}
        onCancel={props.onCancelSql}
        onPage={props.onPage}
      />
    ) : (
      <FilterPane
        columns={dataset.columns}
        symbols={dataset.symbols}
        datasetRows={dataset.rows}
        shownColumns={view.columns}
        shownSymbols={view.symbols}
        from={view.from}
        to={view.to}
        typed={model.period}
        filters={view.filters}
        sort={view.sort}
        page={view.page}
        draft={model.draft}
        rows={props.rows}
        onColumns={props.onColumns}
        onSymbols={props.onSymbols}
        onPeriod={props.onPeriod}
        onPeriodText={props.onPeriodText}
        onDraft={props.onDraft}
        onAdd={props.onAddFilter}
        onRemove={props.onRemoveFilter}
        onUnsort={props.onUnsort}
        onClear={props.onClearFilters}
        onSort={props.onSort}
        onPage={props.onPage}
        onRetry={props.onRetryRows}
        bar={pc}
      />
    );

  return (
    <Screen
      title={dataset.id}
      subtitle={subtitle}
      back={back}
      large
      status={!dataset.valid ? { tone: "danger", label: "Invalid" } : dataset.live ? { tone: "info", label: "Live" } : undefined}
      aside={
        <>
          {pc && !dataset.valid ? <Badge label="Invalid" tone="danger" icon="alert" /> : null}
          {pc && dataset.live ? <Badge label="Live" tone="info" dot /> : null}
          {pc ? (
            <>
              {dataset.kind === "market" && !job && missingOf(dataset).length > 0 ? (
                <Button variant="secondary" icon="download" label={`Download ${missingOf(dataset).length} missing`} onPress={props.onDownload} />
              ) : dataset.refreshable && !job ? (
                <Button variant="secondary" icon="refresh" label="Update" context={dataset.id} onPress={props.onRefresh} />
              ) : null}
              {job ? null : <Button variant="ghost" icon="trash" label="Delete data" popup="dialog" onPress={props.onDelete} />}
              <Button variant="ghost" icon="panelRight" label="Facts" pressed={!view.factsHidden} onPress={() => props.onFacts(!view.factsHidden)} />
            </>
          ) : null}
        </>
      }
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The dataset could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${state.error.message} What you see is from the last time it loaded.`}
        </Notice>
      ) : null}
      {job ? (
        <Stack gap={1}>
          <Stack direction="row" gap={3} align="center" justify="between" wrap>
            <Text size="sm" weight="medium">{`Updating: ${job.percent} %, downloading ${job.label}`}</Text>
            {pc ? <Button variant="ghost" size="sm" icon="close" label="Cancel" context="the update" onPress={props.onCancel} /> : null}
          </Stack>
          <ProgressBar label={`Update of ${dataset.id}`} value={job.percent / 100} />
        </Stack>
      ) : null}
      {model.announcement ? (
        <Notice tone={model.announcement.tone} title={model.announcement.text} secondaryAction={{ label: "Dismiss", onPress: props.onDismiss }} />
      ) : null}
      {dataset.valid ? null : (
        <Notice tone="danger" title={`This dataset is invalid: ${dataset.problems.length} ${dataset.problems.length === 1 ? "problem" : "problems"} found`}>
          <Stack gap={1}>
            {dataset.problems.map((problem) => (
              <Text key={problem} size="sm">
                {problem}
              </Text>
            ))}
          </Stack>
        </Notice>
      )}
      <Panes
        placement={pc ? "side" : "below"}
        columns={!pc}
        sideLabel="About this dataset"
        main={
          <>
            {pc ? (
              <ExploreBar
                view={view.view}
                onView={props.onView}
                symbols={dataset.symbols}
                shown={view.symbols}
                onSymbols={props.onSymbols}
                from={view.from}
                to={view.to}
                first={dataset.start ? dataset.start.slice(0, 10) : null}
                last={dataset.end ? dataset.end.slice(0, 10) : null}
                onPeriod={props.onPeriod}
                bar={dataset.interval}
                count={countText}
              />
            ) : (
              <Stack direction="row">
                <Segmented
                  label="How to look at the rows"
                  value={view.view}
                  options={[
                    { value: "table", label: "Table" },
                    { value: "chart", label: "Chart" },
                  ]}
                  onChange={(value) => props.onView(value === "chart" ? value : "table")}
                />
              </Stack>
            )}
            {!pc && props.asked === "sql" ? (
              <Text size="sm" tone="muted">
                SQL queries are on the PC. The table of the rows is shown here.
              </Text>
            ) : null}
            {pane}
          </>
        }
        side={
          pc && view.factsHidden ? null : (
            <FactsPanel
              dataset={dataset}
              stats={props.stats}
              changed={model.changed}
              statsSymbol={model.statsSymbol}
              onSymbolList={props.onSymbolList}
              onDownload={props.onDownload}
              onStatsSymbol={props.onStatsSymbol}
              onRetryStats={props.onRetryStats}
            />
          )
        }
      />
      {pc ? props.dialog : null}
    </Screen>
  );
}

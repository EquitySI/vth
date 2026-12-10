import { useState } from "react";
import type { LibraryRow } from "../../design/contract/alphas";
import {
  Badge,
  Button,
  ChoiceSheet,
  Dot,
  EmptyState,
  FloatingBar,
  GroupCard,
  GroupList,
  Notice,
  Parts,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Text,
  useDevice,
  type GroupRow,
} from "../../design/primitives";
import { ResultLine } from "../runs/metricColumns";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { datasetsShort } from "../universe-shared/resolve";
import { MARK_WORD, SORT_CHOICES, hasQuery, loadErrors, pageSizeOf, sortChoiceOf, visibleRows } from "./alphasModel";
import { Broken, Changes, summary, type AlphasViewProps } from "./AlphasView";
import { ErrorText } from "./parts";

// S-04 on the phone and tablet: the library as grouped rows, the search floating over it and the sort in a sheet.
// Creating an alpha, the pool and the auto-evaluation switch are the PC's.

function appRow(row: LibraryRow, props: AlphasViewProps, now: Date, open: string | null): GroupRow {
  const mark = props.fresh?.[row.name];
  const metrics = row.error ? null : row.metrics;
  const state = row.error ? (
    <Dot key="state" tone="danger" label={mark === "error" ? MARK_WORD.error : "Does not load"} />
  ) : row.metrics === null ? (
    <Dot key="state" tone="muted" label="No backtest" />
  ) : null;
  return {
    id: row.name,
    title: row.name,
    wrap: true,
    second: (
      <Parts
        items={[
          state,
          mark && mark !== "error" ? <Badge key="mark" label={MARK_WORD[mark]} tone="info" /> : null,
          open === row.name ? <Badge key="showing" label="Showing" tone="info" quiet /> : null,
          row.error ?? (row.description === "" ? "No description" : row.description),
        ]}
      />
    ),
    meta: <Parts items={[row.universe === null ? null : datasetsShort(row.universe), plural(row.runs, "run")]} />,
    time: row.modified ? formatAgo(row.modified, now) : undefined,
    below: metrics === null ? undefined : <ResultLine label={`Newest result of ${row.name}`} metrics={metrics} />,
    current: open === row.name,
    onPress: () => props.onOpen(row.name),
    openLabel: `Open alpha ${row.name}`,
  };
}

export function AppAlphas(props: AlphasViewProps) {
  const { state, model, onRetry } = props;
  const { widthClass } = useDevice();
  const now = useNow();
  const [sorting, setSorting] = useState(false);
  const data = state.data;
  const screen = { title: "Alphas", large: true, views: true } as const;
  if (state.status === "loading") {
    return (
      <Screen {...screen} subtitle="Loading the alphas">
        <GroupCard>
          <Skeleton label="Loading the alphas" rows={8} slow={state.slow} />
        </GroupCard>
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen {...screen}>
        <Notice tone="danger" title="The alphas did not load" action={{ label: "Try again", onPress: onRetry }}>
          <ErrorText error={state.error} />
        </Notice>
      </Screen>
    );
  }
  const aside = state.stale && !state.error ? <Spinner label="Updating the alphas" /> : undefined;
  if (state.status === "empty") {
    return (
      <Screen {...screen} aside={aside}>
        <EmptyState icon="monitor" title="No alphas on the PC">
          <Text tone="muted">Create an alpha on the PC. It appears here when it is saved.</Text>
        </EmptyState>
      </Screen>
    );
  }
  const size = pageSizeOf("app");
  const rows = visibleRows(data.items, model, size);
  const remaining = rows.matching - rows.rows.length;
  const open = widthClass === "tablet" ? model.open : null;
  return (
    <>
      <Screen
        {...screen}
        subtitle={`${summary(data.items, model)}. Updated ${formatAgo(state.fetched_at, now)}.`}
        aside={aside}
        dock={
          <FloatingBar
            filter={{ label: "Sort by", onPress: () => setSorting(true) }}
            search={{ label: "Search alphas", value: model.query, onChange: props.onQuery }}
          />
        }
      >
        {state.stale && state.error ? (
          <Notice tone="warning" title="The alphas could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        <Broken rows={loadErrors(data.items)} />
        <Changes fresh={props.fresh ?? {}} />
        {rows.rows.length === 0 ? (
          <EmptyState icon="search" title="No alphas match this search" action={{ label: "Clear search", onPress: () => props.onQuery(""), variant: "secondary" }}>
            <Text tone="muted">Search by a part of a name, a description or a tag.</Text>
          </EmptyState>
        ) : (
          <GroupList label="Alphas" rows={rows.rows.map((row) => appRow(row, props, now, open))} />
        )}
        {remaining > 0 ? (
          <Stack gap={2}>
            <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.rows.length)} of ${formatCount(rows.matching)} alphas`}</Text>
            <Button label={`Show ${formatCount(Math.min(size, remaining))} more`} variant="secondary" fill onPress={props.onMore} />
          </Stack>
        ) : hasQuery(model) && rows.matching > 0 ? (
          <Text size="sm" tone="muted" align="center" announce>{`${formatCount(rows.matching)} of ${formatCount(rows.total)} alphas match`}</Text>
        ) : null}
        <Text size="sm" tone="muted">{`Auto-evaluation is ${data.auto_eval ? "on" : "off"}. Change it on the PC.`}</Text>
      </Screen>
      {sorting ? (
        <ChoiceSheet
          title="Sort by"
          onClose={() => setSorting(false)}
          fields={[
            {
              id: "sort",
              label: "Sort by",
              value: sortChoiceOf(model.sort),
              options: SORT_CHOICES,
              onChange: (value) => {
                const choice = SORT_CHOICES.find((candidate) => candidate.value === value);
                if (choice) {
                  props.onSortBy(choice.sort);
                }
              },
            },
          ]}
        />
      ) : null}
    </>
  );
}

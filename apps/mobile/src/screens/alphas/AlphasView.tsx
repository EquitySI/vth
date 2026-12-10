import { useState, type ReactNode } from "react";
import type { AlphaLibrary, AlphaRow } from "../../api/research";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  ChoiceSheet,
  Dot,
  EmptyState,
  FloatingBar,
  GroupCard,
  GroupList,
  ListDetail,
  Notice,
  PaneProvider,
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
import { OnPcNote } from "../universe-shared/OnPcNote";
import { namesShort } from "../universe-shared/resolve";
import { SORT_CHOICES, counts, hasQuery, loadErrors, sortChoiceOf, visibleRows, type AlphasModel, type AlphasSort, APP_PAGE } from "./alphasModel";
import { ErrorText } from "./parts";

// S-04 on the phone and tablet (Spec 16 sections 15 and 18.4): the library as grouped rows, the search floating over
// it and the sort in a sheet; a tablet shows the alpha it opened beside the list, a phone opens it as its own screen.
// Creating an alpha, the pool and the auto-evaluation switch are the PC's.

export interface AlphasViewProps {
  state: ScreenState<AlphaLibrary>;
  model: AlphasModel;
  /** The alpha that is open beside the list (tablet). */
  detail?: ReactNode;
  onQuery: (value: string) => void;
  onSortBy: (sort: AlphasSort) => void;
  onMore: () => void;
  onOpen: (name: string) => void;
  onRetry: () => void;
}

/** "7 alphas, 6 with a backtest": what the library holds, or how much of it a search leaves. */
export function summary(items: readonly AlphaRow[], model: AlphasModel): string {
  const { alphas, withRuns } = counts(items);
  const found = hasQuery(model) ? `${plural(visibleRows(items, model).matching, "alpha")} match, of ${formatCount(alphas)}` : plural(alphas, "alpha");
  return `${found}, ${formatCount(withRuns)} with a backtest`;
}

/** The alphas that do not load, with the first three reasons. */
export function Broken({ rows }: { rows: readonly AlphaRow[] }) {
  if (rows.length === 0) {
    return null;
  }
  return (
    <Notice tone="warning" title={`${plural(rows.length, "alpha")} ${rows.length === 1 ? "does" : "do"} not load`}>
      <Stack gap={1}>
        {rows.slice(0, 3).map((row) => (
          <Text key={row.name} size="sm">{`${row.name}: ${row.error ?? ""}`}</Text>
        ))}
        {rows.length > 3 ? <Text size="sm" tone="muted">{`And ${formatCount(rows.length - 3)} more, each marked in the list.`}</Text> : null}
      </Stack>
    </Notice>
  );
}

function appRow(row: AlphaRow, props: AlphasViewProps, now: Date, open: string | null): GroupRow {
  const metrics = row.error ? null : row.metrics;
  const state = row.error ? <Dot key="state" tone="danger" label="Does not load" /> : row.metrics === null ? <Dot key="state" tone="muted" label="No backtest" /> : null;
  return {
    id: row.name,
    title: row.name,
    wrap: true,
    second: <Parts items={[state, open === row.name ? <Badge key="showing" label="Showing" tone="info" quiet /> : null, row.error ?? (row.description === "" ? "No description" : row.description)]} />,
    meta: <Parts items={[namesShort(row.datasets), plural(row.runs, "run")]} />,
    time: row.modified ? formatAgo(row.modified, now) : undefined,
    below: metrics === null ? undefined : <ResultLine label={`Newest result of ${row.name}`} metrics={metrics} />,
    current: open === row.name,
    onPress: () => props.onOpen(row.name),
    openLabel: `Open alpha ${row.name}`,
  };
}

function Library(props: AlphasViewProps) {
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
          <Skeleton label="Loading the alphas" shape="grouped" rows={8} slow={state.slow} />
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
  const rows = visibleRows(data.items, model, APP_PAGE);
  const remaining = rows.matching - rows.rows.length;
  const open = widthClass === "tablet" ? model.open : null;
  return (
    <>
      <Screen
        {...screen}
        subtitle={`${summary(data.items, model)}. Updated ${formatAgo(state.fetched_at, now)}.`}
        aside={aside}
        dock={<FloatingBar filter={{ label: "Sort by", onPress: () => setSorting(true) }} search={{ label: "Search alphas", value: model.query, onChange: props.onQuery }} />}
      >
        {state.stale && state.error ? (
          <Notice tone="warning" title="The alphas could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        <Broken rows={loadErrors(data.items)} />
        {rows.rows.length === 0 ? (
          <EmptyState icon="search" title="No alphas match this search" action={{ label: "Clear search", onPress: () => props.onQuery(""), variant: "secondary" }}>
            <Text tone="muted">Search by a part of a name or a description.</Text>
          </EmptyState>
        ) : (
          <GroupList label="Alphas" rows={rows.rows.map((row) => appRow(row, props, now, open))} />
        )}
        <OnPcNote>Creating an alpha, the pool and Optimize are on the PC.</OnPcNote>
        {remaining > 0 ? (
          <Stack gap={2}>
            <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.rows.length)} of ${formatCount(rows.matching)} alphas`}</Text>
            <Button label={`Show ${formatCount(Math.min(APP_PAGE, remaining))} more`} variant="secondary" fill onPress={props.onMore} />
          </Stack>
        ) : hasQuery(model) && rows.matching > 0 ? (
          <Text size="sm" tone="muted" align="center" announce>{`${formatCount(rows.matching)} of ${formatCount(rows.total)} alphas match`}</Text>
        ) : null}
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

export function AlphasView(props: AlphasViewProps) {
  const { widthClass } = useDevice();
  const list = <Library {...props} />;
  if (widthClass === "tablet") {
    return (
      <ListDetail
        widthClass={widthClass}
        list={list}
        detail={props.detail ? <PaneProvider focused={false}>{props.detail}</PaneProvider> : undefined}
        placeholder={
          <PaneProvider focused={false}>
            <EmptyState icon="flask" title="Pick an alpha" headingLevel={2}>
              <Text tone="muted">Its results, parameters and source show here.</Text>
            </EmptyState>
          </PaneProvider>
        }
      />
    );
  }
  return list;
}

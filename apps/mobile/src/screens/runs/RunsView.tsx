import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { Run, RunKind, RunState, RunsFilters, RunsSort, RunsView as RunsContent } from "../../design/contract/runs";
import {
  Badge,
  Button,
  ChoiceSheet,
  DockCard,
  Dot,
  EmptyState,
  FloatingBar,
  GroupCard,
  GroupList,
  ListDetail,
  Notice,
  PaneProvider,
  Parts,
  ProgressBar,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Text,
  useDevice,
  type DotTone,
  type GroupRow,
} from "../../design/primitives";
import { limitFor } from "../compare/model";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDuration, plural } from "../shared/format";
import { BLOCK_WORD, KIND_WORD, LIMIT_WORD, STATE_WORD, metricOf } from "./format";
import { ResultLine } from "./metricColumns";
import { COMPARE_LIMIT, MIN_COMPARE, SORT_CHOICES, compareBlock, hasFilters, heldSelection, pickableCount, sortChoiceOf } from "./runsModel";

// S-08 on the phone and tablet (Spec 16 sections 15 and 18.8): the runs as grouped rows, the filters and the sort in a
// sheet. Select turns the rows into checkboxes and holds Compare over the list. A row opens the run, which links to its
// alpha. A tablet shows the run it opened beside the list.

export interface RunsViewProps {
  state: ScreenState<RunsContent>;
  /** The app's select mode is on, and the runs picked for Compare. */
  selecting?: boolean;
  selected?: readonly string[];
  /** The run shown beside the list (tablet). */
  openId?: string | null;
  /** The run's own screen, beside the list on a tablet. */
  detail?: ReactNode;
  loadingMore?: boolean;
  moreFailed?: boolean;
  /** The sheet of filters and sort is open. */
  filtersOpen?: boolean;
  /** The filters and the sort the person has asked for, which the controls show while the answer is still on its way. */
  asked?: Pick<RunsContent, "filters" | "sort"> | undefined;
  onFilter: (filters: Partial<RunsFilters>) => void;
  onClearFilters: () => void;
  onSortBy: (sort: RunsSort) => void;
  onMore: () => void;
  onToggle: (id: string) => void;
  onStartSelect: () => void;
  onEndSelect: () => void;
  onToggleFilters: () => void;
  onCompare: () => void;
  onOpen: (id: string) => void;
  onRetry: () => void;
}

export const STATE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All statuses" },
  ...(["running", "succeeded", "failed", "cancelled"] as const).map((state) => ({ value: state, label: STATE_WORD[state] })),
];

export const KIND_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All kinds" },
  ...(["backtest", "optimization"] as const).map((kind) => ({ value: kind, label: KIND_WORD[kind] })),
];

const DOT: Record<RunState, DotTone> = { running: "info", succeeded: "success", failed: "danger", cancelled: "muted" };

export function errorText(state: ScreenState<RunsContent>): ReactNode {
  const error = state.error;
  if (!error) {
    return "The server did not answer.";
  }
  return (
    <Stack gap={2}>
      <Text>{error.message}</Text>
      {error.problems.map((problem) => (
        <Text key={`${problem.field}:${problem.message}`} size="sm" tone="muted">{`${problem.field}: ${problem.message}`}</Text>
      ))}
    </Stack>
  );
}

/** The five figures of a run: none for an optimization, whose result is its steps. */
export function lineOf(run: Run) {
  return run.kind === "optimization" ? null : run.metrics;
}

/** What kind of run it is. */
export function kindLine(run: Run): string {
  if (run.book) {
    return `Book of ${run.book.legs} legs`;
  }
  const combinations = metricOf(run, "combinations");
  return run.kind === "optimization" && combinations !== null ? `Optimization, ${plural(combinations, "step")}` : KIND_WORD[run.kind];
}

interface RowContext {
  props: RunsViewProps;
  now: Date;
  openId: string | null;
  picking: boolean;
  held: readonly string[];
  limit: number;
}

/** Under a row: the progress of a run going, why one failed, or its five figures; and why it cannot be picked. */
function Below({ run, now, note, quiet }: { run: Run; now: Date; note: string | null; quiet: boolean }) {
  const result = lineOf(run);
  return (
    <Stack gap={1}>
      {note ? <Text size="sm" tone="muted">{note}</Text> : null}
      {run.state === "running" ? (
        <Stack gap={1}>
          <Stack direction="row" gap={2} align="center">
            <ProgressBar label={`Progress of run ${run.id}`} value={(run.progress ?? 0) / 100} />
            <Text variant="number" size="sm">{`${run.progress ?? 0} %`}</Text>
          </Stack>
          <Text size="sm" tone="muted">{`${formatDuration(now.getTime() - new Date(run.created).getTime())} elapsed`}</Text>
        </Stack>
      ) : null}
      {run.state === "failed" && run.error ? <Text size="sm" tone="danger" lines={2}>{run.error}</Text> : null}
      {result === null ? null : <ResultLine label={`Result of ${run.id}`} metrics={result} quiet={quiet} />}
    </Stack>
  );
}

function appRow(run: Run, { props, now, openId, picking, held, limit }: RowContext): GroupRow {
  const checked = held.includes(run.id);
  const block = compareBlock(run);
  const note = !picking || checked ? null : block !== null ? BLOCK_WORD[block] : held.length >= limit ? LIMIT_WORD : null;
  const below = note !== null || run.state === "running" || (run.state === "failed" && Boolean(run.error)) || lineOf(run) !== null;
  return {
    id: run.id,
    title: run.id,
    mono: true,
    wrap: true,
    second: <Parts items={[<Dot key="state" tone={DOT[run.state]} label={STATE_WORD[run.state]} />, run.alpha]} />,
    // A backtest is the usual kind and is not said.
    meta: <Parts items={[run.dataset, run.kind !== "backtest" || run.book ? kindLine(run) : null, openId === run.id ? <Badge key="showing" label="Showing" tone="info" quiet /> : null]} />,
    time: formatAgo(run.created, now),
    below: below ? <Below run={run} now={now} note={note} quiet={picking} /> : undefined,
    muted: note !== null,
    current: openId === run.id,
    ...(picking
      ? {
          pick: {
            label: `Select run ${run.id} for Compare`,
            checked,
            disabled: !checked && (held.length >= limit || block !== null),
            onChange: () => props.onToggle(run.id),
          },
        }
      : { onPress: () => props.onOpen(run.id), openLabel: `Open run ${run.id}` }),
  };
}

/** The select mode's card over the list: what is picked, why Compare is off, and Compare. */
function CompareCard({ runs, picked, limit, onCompare }: { runs: readonly Run[]; picked: readonly string[]; limit: number; onCompare: () => void }) {
  const count = picked.length;
  const full = count >= limit;
  const nothing = count === 0 && pickableCount(runs) === 0;
  const status = full ? `${count} of ${limit} selected. Remove one to pick another.` : `${count} of ${limit} selected`;
  const hint = full
    ? limit < COMPARE_LIMIT
      ? "A phone chart shows 3 runs readably."
      : `Compare takes ${limit} runs at most.`
    : nothing
      ? "Nothing to compare yet: no finished backtest in this list."
      : count < MIN_COMPARE
        ? "Pick two runs to compare."
        : null;
  return (
    <DockCard label="Compare the picked runs">
      <Stack direction="row" gap={3} align="center" justify="between" wrap>
        <Stack gap={1}>
          <Text weight="medium" variant={full ? "body" : "number"} tone={full ? "warning" : "default"} announce>{status}</Text>
          {hint ? <Text size="sm" tone="muted">{hint}</Text> : null}
        </Stack>
        <Button label={count >= MIN_COMPARE ? `Compare ${count} runs` : "Compare"} icon="chart" disabled={count < MIN_COMPARE} onPress={onCompare} />
      </Stack>
    </DockCard>
  );
}

function Filters({ props, data }: { props: RunsViewProps; data: RunsContent }) {
  const { filters, sort } = props.asked ?? data;
  const alphas = filters.alpha !== null && !data.alphas.includes(filters.alpha) ? [filters.alpha, ...data.alphas] : data.alphas;
  return (
    <ChoiceSheet
      title="Filters and sort"
      onClose={props.onToggleFilters}
      clear={hasFilters(filters) ? props.onClearFilters : undefined}
      fields={[
        { id: "state", label: "Status", value: filters.state ?? "", options: STATE_OPTIONS, onChange: (value) => props.onFilter({ state: value === "" ? null : (value as RunState) }) },
        {
          id: "alpha",
          label: "Alpha",
          value: filters.alpha ?? "",
          options: [{ value: "", label: "All alphas" }, ...alphas.map((name) => ({ value: name, label: name }))],
          onChange: (value) => props.onFilter({ alpha: value === "" ? null : value }),
        },
        { id: "kind", label: "Kind", value: filters.kind ?? "", options: KIND_OPTIONS, onChange: (value) => props.onFilter({ kind: value === "" ? null : (value as RunKind) }) },
        {
          id: "sort",
          label: "Sort by",
          value: sortChoiceOf(sort),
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
  );
}

function RunsList(props: RunsViewProps) {
  const { state, onRetry } = props;
  const device = useDevice();
  const now = useNow();
  const data = state.data;
  const screen = { title: "Runs", large: true, views: true } as const;

  if (state.status === "loading") {
    return (
      <Screen {...screen} subtitle="Loading the runs">
        <GroupCard>
          <Skeleton label="Loading the runs" shape="grouped" rows={8} slow={state.slow} />
        </GroupCard>
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen {...screen}>
        <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: onRetry }}>
          {errorText(state)}
        </Notice>
      </Screen>
    );
  }

  const { page } = data;
  const { filters } = props.asked ?? data;
  const selecting = props.selecting === true;
  const limit = limitFor(device);
  const picked = heldSelection(props.selected ?? [], limit);
  const refreshing = state.stale && !state.error && !selecting;
  const aside = (
    <>
      {refreshing ? <Spinner label="Updating the runs" /> : null}
      {selecting ? (
        <Button label="Cancel" icon="close" variant="secondary" onPress={props.onEndSelect} context="selecting runs" />
      ) : page.items.length > 0 && state.status !== "empty" ? (
        <Button label="Select" icon="check" variant="secondary" onPress={props.onStartSelect} context="runs to compare" />
      ) : null}
    </>
  );
  if (state.status === "empty") {
    return (
      <Screen {...screen} aside={aside}>
        <EmptyState icon="monitor" title="No runs yet">
          <Text tone="muted">Run a backtest on the PC. It appears here when it is done.</Text>
        </EmptyState>
      </Screen>
    );
  }

  const counted = page.total === 0 ? "No runs match" : `${plural(page.total, "run")}${hasFilters(data.filters) ? " match" : ""}`;
  const subtitle = selecting ? `${picked.length} of ${limit} selected` : `${counted}. Updated ${formatAgo(state.fetched_at, now)}.`;
  const count = [filters.alpha, filters.state, filters.kind, filters.profile, filters.dataset].filter((value) => value !== null).length;
  // A profile or a dataset filter comes from a link and has no control here: it is said in words.
  const linked = [filters.profile ? `profile ${filters.profile}` : null, filters.dataset ? `dataset ${filters.dataset}` : null].filter(Boolean).join(", ");
  const context: RowContext = { props, now, openId: device.widthClass !== "phone" && props.detail ? (props.openId ?? null) : null, picking: selecting, held: picked, limit };
  const remaining = page.total - page.items.length;
  return (
    <>
      <Screen
        {...screen}
        subtitle={subtitle}
        aside={aside}
        dock={
          <>
            {selecting ? <CompareCard runs={page.items} picked={picked} limit={limit} onCompare={props.onCompare} /> : null}
            <FloatingBar filter={{ label: count > 0 ? `Filters and sort, ${count} on` : "Filters and sort", on: count > 0, onPress: props.onToggleFilters }} />
          </>
        }
      >
        {state.stale && state.error ? (
          <Notice tone="warning" title="The runs could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        {linked ? <Text size="sm" tone="muted">{`Only ${linked}`}</Text> : null}
        {page.items.some((run) => run.state === "running") ? (
          <Text size="sm" tone="muted" announce>{`${plural(page.items.filter((run) => run.state === "running").length, "run")} running. Progress updates every 10 s.`}</Text>
        ) : null}
        {page.items.length === 0 ? (
          <EmptyState icon="search" title="No runs match these filters" action={{ label: "Clear filters", onPress: props.onClearFilters, variant: "secondary" }}>
            <Text tone="muted">Change a filter, or clear them to see every run.</Text>
          </EmptyState>
        ) : (
          <GroupList label="Runs" rows={page.items.map((run) => appRow(run, context))} />
        )}
        {page.items.length === 0 ? null : remaining > 0 ? (
          <Stack gap={2}>
            <Text size="sm" tone="muted" align="center">{`Showing ${formatCount(page.items.length)} of ${formatCount(page.total)} runs`}</Text>
            {props.moreFailed ? <Text size="sm" tone="danger" align="center">The next runs did not load. Press the button to try again.</Text> : null}
            <Button label={`Show ${formatCount(Math.min(page.page_size, remaining))} more`} variant="secondary" fill busy={props.loadingMore === true} onPress={props.onMore} />
          </Stack>
        ) : (
          <Text size="sm" tone="muted" align="center">{`All ${plural(page.total, "run")} shown`}</Text>
        )}
      </Screen>
      {props.filtersOpen ? <Filters props={props} data={data} /> : null}
    </>
  );
}

export function RunsView(props: RunsViewProps) {
  const { widthClass } = useDevice();
  const list = <RunsList {...props} />;
  if (widthClass === "tablet" && props.state.status !== "empty") {
    return (
      <ListDetail
        widthClass={widthClass}
        list={list}
        detail={props.detail ? <PaneProvider focused={false}>{props.detail}</PaneProvider> : undefined}
        placeholder={
          <PaneProvider focused={false}>
            <EmptyState icon="runs" title="Pick a run" headingLevel={2}>
              <Text tone="muted">Its result, curve and trades show here.</Text>
            </EmptyState>
          </PaneProvider>
        }
      />
    );
  }
  return list;
}
export type { RunsSort };

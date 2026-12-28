import { useState, type ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunRange, RunsBoard } from "../../design/contract/schedules";
import { Button, ChoiceSheet, EmptyState, ListToolbar, Notice, RunLegend, RunTimeline, Screen, Segmented, Skeleton, Stack, Tabs, Text, useDevice, useSectionNav } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { RUN_LABEL } from "./format";
import { RunList, type RunListProps } from "./RunList";
import { RANGES, RUN_STATES, nowPlace, ticksOf, timelineRows, type RunStateFilter, type TimelineHandlers } from "./timeline";

// The runs of every schedule (S-23): a timeline over the last 24 hours or 7 days and a little ahead, one row a
// schedule and one mark a run, and under it the same runs as a list, each with the chat it opened.

export interface RunsFilters {
  range: RunRange;
  bot: string | null;
  state: RunStateFilter;
}

export const DEFAULT_RUNS_FILTERS: RunsFilters = { range: "24h", bot: null, state: "all" };

/** Rows of the timeline and of the list shown first, and added by "Show more". */
export const TIMELINE_ROWS = 30;
export const RUN_ROWS = 50;

export interface RunsViewProps {
  state: ScreenState<RunsBoard>;
  filters: RunsFilters;
  /** How many times "Show more" was pressed under the timeline and under the list. */
  pages?: { rows: number; runs: number } | undefined;
  onFilter: (change: Partial<RunsFilters>) => void;
  onMore: (what: "rows" | "runs") => void;
  onRetry: () => void;
  onView: (view: "list" | "runs") => void;
  onOpenSession: TimelineHandlers["onOpenSession"];
  onOpenSchedule: NonNullable<TimelineHandlers["onOpenSchedule"]>;
  /** Reads a command run's log. */
  onLog?: RunListProps["onLog"];
  /** The main and its workers, for the Node column; null until read, or when no run names a worker. */
  nodes?: RunListProps["nodes"];
  onOpenNode?: RunListProps["onOpenNode"];
  onOpenJob?: RunListProps["onOpenJob"];
}

/** The two views of Schedules: what is set up, and what ran. On the PC they are the tabs of the Schedules section, under
 * the page's title (its place in the left bar), so the page draws no second row of them. */
export function ScheduleViews({ view, onView, children }: { view: "list" | "runs"; onView: (view: "list" | "runs") => void; children: ReactNode }) {
  const nav = useSectionNav();
  if (nav?.section === "schedules" && nav.tabs.length > 0) {
    return children;
  }
  return (
    <Tabs
      label="Schedules and runs"
      tabs={[
        { id: "list", label: "Schedules" },
        { id: "runs", label: "Runs" },
      ]}
      active={view}
      onSelect={(id) => onView(id === "runs" ? "runs" : "list")}
    >
      {children}
    </Tabs>
  );
}

function Body({ board, props }: { board: RunsBoard; props: RunsViewProps }) {
  const { filters, pages = { rows: 0, runs: 0 } } = props;
  const rows = timelineRows(board, filters.state, props);
  const runs = board.runs.filter((run) => filters.state === "all" || run.status === filters.state);
  const shownRows = rows.slice(0, TIMELINE_ROWS * (pages.rows + 1));
  const shownRuns = runs.slice(0, RUN_ROWS * (pages.runs + 1));
  const app = useDevice().platform === "app";
  const [filtering, setFiltering] = useState(false);
  const bots = [{ value: "", label: "All agents" }, ...board.bots.map((bot) => ({ value: bot.id, label: bot.name }))];
  const states = [{ value: "all", label: "All states" }, ...RUN_STATES.map((value) => ({ value, label: RUN_LABEL[value] }))];
  const range = <Segmented label="Range" value={filters.range} options={RANGES} onChange={(value) => props.onFilter({ range: value as RunRange })} />;
  const onBot = (bot: string) => props.onFilter({ bot: bot === "" ? null : bot });
  const onState = (value: string) => props.onFilter({ state: value as RunStateFilter });
  const filtered = filters.bot !== null || filters.state !== "all";
  return (
    <Stack gap={4}>
      {app ? (
        <Stack direction="row" gap={3} align="center" justify="between" wrap>
          {range}
          <Button variant="secondary" icon="filter" label="Filter the runs" popup="dialog" pressed={filtered} onPress={() => setFiltering(true)} />
        </Stack>
      ) : (
        // The bar of every list of the PC: the range first, then one Filter menu with removable chips, and the count.
        <ListToolbar
          label="Filter the runs"
          lead={range}
          filters={{
            fields: [
              { id: "bot", label: "Agent", options: bots.slice(1), values: filters.bot === null ? [] : [filters.bot] },
              { id: "state", label: "State", options: states.slice(1), values: filters.state === "all" ? [] : [filters.state] },
            ],
            onChange: (field, values) => (field === "bot" ? onBot(values.at(-1) ?? "") : onState(values.at(-1) ?? "all")),
            onClear: () => props.onFilter({ bot: null, state: "all" }),
          }}
          count={filtered ? `${formatCount(runs.length)} of ${formatCount(board.runs.length)} runs` : plural(runs.length, "run")}
        />
      )}
      {filtering && app ? (
        <ChoiceSheet
          title="Filter the runs"
          onClose={() => setFiltering(false)}
          clear={filtered ? () => props.onFilter({ bot: null, state: "all" }) : undefined}
          fields={[
            { id: "bot", label: "Agent", value: filters.bot ?? "", options: bots, onChange: onBot },
            { id: "state", label: "State", value: filters.state, options: states, onChange: onState },
          ]}
        />
      ) : null}
      {rows.length === 0 ? (
        <EmptyState icon="calendar" title="No schedules">
          Runs show here once a schedule exists.
        </EmptyState>
      ) : (
        <Stack gap={2}>
          <RunTimeline label={`Runs on a timeline, ${filters.range === "24h" ? "24 hours" : "7 days"}`} rows={shownRows} ticks={ticksOf(board)} now={nowPlace(board)} />
          <Stack direction="row" gap={4} align="center" wrap>
            <RunLegend states={["ok", "running", "failed", "timeout", "skipped", "upcoming"]} />
            <Text size="xs" tone="muted">Times are UTC.</Text>
            {rows.length > shownRows.length ? (
              <Button size="sm" variant="link" label={`Show more schedules (${formatCount(shownRows.length)} of ${formatCount(rows.length)})`} onPress={() => props.onMore("rows")} />
            ) : null}
          </Stack>
        </Stack>
      )}
      {runs.length === 0 ? (
        <Text tone="muted">{filters.state === "all" ? "No run in this range." : `No ${RUN_LABEL[filters.state].toLowerCase()} run in this range.`}</Text>
      ) : (
        <RunList label="Runs" runs={shownRuns} onOpenSession={props.onOpenSession} onOpenSchedule={props.onOpenSchedule} onLog={props.onLog} nodes={props.nodes} onOpenNode={props.onOpenNode} onOpenJob={props.onOpenJob} />
      )}
      {board.more ? <Text tone="muted" announce>1,000 runs shown</Text> : null}
      {runs.length > shownRuns.length ? (
        <Stack direction="row" gap={3} align="center" wrap>
          <Text tone="muted" announce>{`Showing ${formatCount(shownRuns.length)} of ${formatCount(runs.length)} runs`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(RUN_ROWS, runs.length - shownRuns.length)} more`} onPress={() => props.onMore("runs")} />
        </Stack>
      ) : null}
    </Stack>
  );
}

export function RunsView(props: RunsViewProps) {
  const { state } = props;
  const board = state.data;
  const failed = board?.runs.filter((run) => run.status === "failed" || run.status === "timeout").length ?? 0;
  return (
    <Screen title="Schedules" large views subtitle={board ? `${plural(board.runs.length, "run")} · ${failed} failed or timed out` : undefined}>
      <ScheduleViews view="runs" onView={props.onView}>
        {state.status === "loading" ? (
          <Skeleton label="Loading the runs" shape="table" rows={8} slow={state.slow} />
        ) : board === null ? (
          <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Body board={board} props={props} />
        )}
      </ScheduleViews>
    </Screen>
  );
}

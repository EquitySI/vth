import type { ScreenState } from "../../../design/contract/common";
import type { Job, JobState, JobsListAnswer, MainLink } from "../../../design/contract/workers";
import { JOB_STATES, MAIN_TARGET } from "../../../design/contract/workers";
import { CellLink, CellText, DataTable, EmptyState, ListToolbar, Notice, Screen, Stack, Text, useColumnChoice, type DataColumn } from "../../../design/primitives";
import { JOB_STATE_LOOK, JobStateChip, MainLinkBanner } from "../parts";
import { useNow } from "../../shared/clock";
import { formatAgo, formatCount } from "../../shared/format";
import { KIND_WORD, chipOf, countsLine, durationOf, filtered, type JobsAddress } from "./jobs";

// All jobs of the main (UX-10 W2, PC): every job it placed, on a worker or on itself, newest first, filtered by state
// and by worker with the toolbar every list has. A row opens the job's page. A pure view.

export interface JobsViewProps {
  state: ScreenState<JobsListAnswer>;
  address: JobsAddress;
  search: string;
  /** Rows that changed since the last read (realtime). */
  fresh?: readonly string[] | undefined;
  open?: "filter" | undefined;
  onSearch: (text: string) => void;
  onFilter: (address: JobsAddress) => void;
  onOpen: (id: string) => void;
  onWorkers: () => void;
  onRetry: () => void;
  /** The page's link to its main; left out, it answers. */
  link?: MainLink | undefined;
}

const COLUMNS = [
  { id: "id", label: "Job", locked: true },
  { id: "command", label: "Command" },
  { id: "kind", label: "Kind" },
  { id: "state", label: "State", locked: true },
  { id: "worker", label: "Worker" },
  { id: "started", label: "Started" },
  { id: "duration", label: "Duration" },
  { id: "attempts", label: "Attempts" },
];

function columns(now: Date, names: (id: string) => string, onOpen: (id: string) => void): DataColumn<Job>[] {
  return [
    {
      id: "id",
      label: "Job",
      priority: 1,
      width: 112,
      primary: true,
      title: (row) => row.id,
      render: (row, cell) => (
        <CellLink mono keep tab={cell.tab} label={`Open job ${row.id}`} onPress={() => onOpen(row.id)}>
          {row.id}
        </CellLink>
      ),
    },
    { id: "command", label: "Command", priority: 1, minWidth: 220, render: (row) => <CellText mono>{row.command}</CellText> },
    { id: "kind", label: "Kind", priority: 3, width: 112, title: (row) => KIND_WORD[row.kind], render: (row) => <CellText>{KIND_WORD[row.kind]}</CellText> },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 132,
      title: (row) => JOB_STATE_LOOK[chipOf(row)].label,
      render: (row, cell) => <JobStateChip state={chipOf(row)} reason={row.attempts.at(-1)?.reason ?? undefined} tab={cell.tab} />,
    },
    {
      id: "worker",
      label: "Worker",
      priority: 2,
      width: 128,
      title: (row) => names(row.worker_id ?? row.placement.target),
      render: (row) => <CellText mono tone={row.state === "queued" ? "muted" : undefined}>{names(row.worker_id ?? row.placement.target)}</CellText>,
    },
    { id: "started", label: "Started", align: "end", priority: 2, width: 96, title: (row) => row.started_at ?? "not yet", render: (row) => <CellText tone="muted">{row.started_at ? formatAgo(row.started_at, now) : "not yet"}</CellText> },
    { id: "duration", label: "Duration", align: "end", priority: 3, width: 88, render: (row) => <CellText number>{durationOf(row, now)}</CellText> },
    { id: "attempts", label: "Attempts", align: "end", priority: 3, width: 84, render: (row) => <CellText number>{formatCount(row.attempts.length)}</CellText> },
  ];
}

export function JobsView(props: JobsViewProps) {
  const { state, address } = props;
  const now = useNow();
  const choice = useColumnChoice("jobs");
  const data = state.data;
  if (state.status === "loading" || (!data && state.status !== "error")) {
    return (
      <Screen title="Jobs" subtitle="Reading the jobs">
        <Stack gap={2}>
          {props.link ? <MainLinkBanner link={props.link} onRetry={props.onRetry} /> : null}
          <ListToolbar label="Search and filter the jobs" search={{ label: "Search jobs", placeholder: "Job id or command", value: "", onChange: props.onSearch }} />
          <DataTable label="Jobs" columns={columns(now, (id) => id, props.onOpen)} rows={[]} rowKey={(row) => row.id} choice={choice} loading slow={state.slow} />
        </Stack>
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen title="Jobs">
        {props.link && props.link.state !== "connected" ? (
          <MainLinkBanner link={props.link} onRetry={props.onRetry} />
        ) : (
          <Notice tone="danger" title="The jobs did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The main did not answer."}
          </Notice>
        )}
      </Screen>
    );
  }
  const names = (id: string) => (id === MAIN_TARGET ? `${data.machines.find((one) => one.id === MAIN_TARGET)?.name ?? "main"} (main)` : (data.machines.find((one) => one.id === id)?.name ?? id));
  const rows = filtered(data, { ...address, q: props.search });
  const narrowed = props.search.trim() !== "" || address.states.length > 0 || address.workers.length > 0;
  const remote = data.viewed_from.from === "remote";
  const subtitle = `${countsLine(data.jobs)}${remote ? `. Seen from ${data.viewed_from.remote_name ?? "a remote"}` : ""}`;
  const clear = () => {
    props.onSearch("");
    props.onFilter({ states: [], workers: [], q: "" });
  };
  return (
    <Screen title="Jobs" subtitle={data.jobs.length === 0 ? "No job yet" : subtitle}>
      <Stack gap={3}>
        {props.link && props.link.state !== "connected" ? (
          <MainLinkBanner link={props.link} onRetry={props.onRetry} />
        ) : state.stale && state.error ? (
          <Notice tone="warning" title="The jobs could not be read again" action={{ label: "Try again", onPress: props.onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        {data.jobs.length === 0 ? (
          <EmptyState icon="terminal" title="No jobs yet" action={{ label: "Open Workers", onPress: props.onWorkers, variant: "secondary" }}>
            <Stack gap={1}>
              <Text>A backtest, an optimization, an alpha check or a data download started from this main shows here, with the worker it ran on.</Text>
              <Text tone="muted" size="sm">
                Start one from an alpha's Setup or Optimize tab, or from Download data. Live trading never runs as a job.
              </Text>
            </Stack>
          </EmptyState>
        ) : (
          <Stack gap={2}>
            <ListToolbar
              label="Search and filter the jobs"
              open={props.open}
              search={{ label: "Search jobs", placeholder: "Job id or command", value: props.search, onChange: props.onSearch }}
              filters={{
                fields: [
                  {
                    id: "state",
                    label: "State",
                    multi: true,
                    options: JOB_STATES.map((one) => ({ value: one, label: `${JOB_STATE_LOOK[one].label} (${data.jobs.filter((job) => job.state === one).length})` })),
                    values: address.states,
                  },
                  {
                    id: "worker",
                    label: "Worker",
                    multi: true,
                    options: data.machines.map((one) => ({ value: one.id, label: names(one.id) })),
                    values: address.workers,
                  },
                ],
                onChange: (field, values) =>
                  props.onFilter(
                    field === "state"
                      ? { ...address, q: props.search, states: values.filter((value): value is JobState => (JOB_STATES as readonly string[]).includes(value)) }
                      : { ...address, q: props.search, workers: values },
                  ),
                onClear: clear,
              }}
              count={narrowed ? `${formatCount(rows.length)} of ${formatCount(data.jobs.length)}` : `${formatCount(data.jobs.length)} jobs`}
              columns={{
                items: COLUMNS,
                visible: choice.wanted ?? COLUMNS.map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            <DataTable
              label="Jobs"
              columns={columns(now, names, props.onOpen)}
              rows={rows}
              rowKey={(row) => row.id}
              choice={choice}
              onOpen={(row) => props.onOpen(row.id)}
              openLabel={(row) => `Open job ${row.id}`}
              fresh={props.fresh ? (row) => props.fresh?.includes(row.id) ?? false : undefined}
              copyId={(row) => row.id}
              empty={<EmptyState icon="search" title="No job matches" action={{ label: "Clear filters", variant: "secondary", onPress: clear }} />}
              footer={{ total: rows.length, noun: "jobs" }}
            />
            <Text size="sm" tone="muted">
              The main keeps every job it placed: where it ran, why it was placed there and each attempt. Live trading, accounts and schedules never run as jobs.
            </Text>
          </Stack>
        )}
      </Stack>
    </Screen>
  );
}

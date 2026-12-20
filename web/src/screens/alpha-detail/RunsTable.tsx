import type { Period } from "../../design/contract/researchHome";
import {
  Badge,
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  PeriodPicker,
  Stack,
  StatusChip,
  Text,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import { dayOf, periodSentence, periodWords, widerPeriod } from "../../design/primitives/period";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatPercent, formatRatio, plural } from "../shared/format";
import { STATE_TONE, STATE_WORD } from "../runs/format";
import { COMPARE_LIMIT } from "../runs/runsModel";
import { KIND_WORDS, RUNS_PER_PAGE, paramChips, periodText, runAddress, runsInside, runsPage, type PageRun } from "./pageModel";

// "Runs of this alpha": one table, newest first, ten to a page. A row opens the run, and two to COMPARE_LIMIT ticked rows
// open Compare. Three figures of every run: total return, Sharpe ratio and max drawdown. With a period, the table holds
// the runs created inside it, has its own period picker, and a period that holds none offers to widen it.

/** The period of the runs table: the one of the address, the day of the first run (a custom range cannot start before
 * it), and the change of it. */
export interface RunsPeriod {
  period: Period;
  earliest: string | null;
  onPeriod: (period: Period) => void;
}

const STATE_ICON = { running: "play", succeeded: "check", failed: "alert", cancelled: "stop" } as const;

export interface RunsTableProps {
  name: string;
  runs: readonly PageRun[];
  total: number;
  page: number;
  picked: readonly string[];
  fresh: ReadonlySet<string>;
  onPage: (page: number) => void;
  onToggle: (id: string) => void;
  onClearPicks: () => void;
  onCompare: () => void;
  onAddress: (address: string) => void;
  /** Left out: every run the page read. */
  runsPeriod?: RunsPeriod | undefined;
}

function figure(run: PageRun, key: string): number | null {
  const value = run.metrics?.[key];
  return typeof value === "number" ? value : null;
}

function columns(props: RunsTableProps, now: Date): DataColumn<PageRun>[] {
  return [
    {
      id: "id",
      label: "Run",
      priority: 1,
      minWidth: 150,
      primary: true,
      title: (run) => `${run.id}, ${KIND_WORDS[run.kind]}`,
      render: (run, cell) => (
        <CellLine>
          <CellLink mono tab={cell.tab} label={`Open run ${run.id}`} onPress={() => props.onAddress(runAddress(run.id))}>
            {run.id}
          </CellLink>
          {props.fresh.has(run.id) ? <StatusChip label="New" tone="info" icon="sparkles" tab={cell.tab} /> : null}
        </CellLine>
      ),
    },
    { id: "kind", label: "Kind", priority: 2, width: 120, render: (run) => <CellText tone={run.kind === "backtest" ? undefined : "muted"}>{KIND_WORDS[run.kind]}</CellText> },
    {
      id: "params",
      label: "Parameters",
      priority: 2,
      width: 260,
      title: (run) => paramChips(run.params).all,
      render: (run) => {
        const chips = paramChips(run.params);
        return (
          <CellLine>
            {chips.shown.map((chip) => (
              <Badge key={chip} label={chip} quiet />
            ))}
            {chips.more > 0 ? <Badge label={`+${chips.more}`} quiet /> : null}
          </CellLine>
        );
      },
    },
    { id: "period", label: "Period", priority: 3, width: 188, title: (run) => periodText(run.from, run.to), render: (run) => <CellText mono>{periodText(run.from, run.to)}</CellText> },
    { id: "profile", label: "Profile", priority: 3, width: 130, render: (run) => <CellText mono>{run.profile || "-"}</CellText> },
    {
      id: "total_return",
      label: "Total return",
      align: "end",
      priority: 1,
      width: 110,
      render: (run) => <CellText number>{formatPercent(figure(run, "total_return"), { sign: true, decimals: 1 })}</CellText>,
    },
    { id: "sharpe_ratio", label: "Sharpe ratio", align: "end", priority: 1, width: 100, render: (run) => <CellText number>{formatRatio(figure(run, "sharpe_ratio"))}</CellText> },
    {
      id: "max_drawdown",
      label: "Max drawdown",
      align: "end",
      priority: 2,
      width: 116,
      render: (run) => <CellText number>{formatPercent(figure(run, "max_drawdown"), { decimals: 1 })}</CellText>,
    },
    {
      id: "state",
      label: "Status",
      priority: 1,
      width: 124,
      render: (run, cell) => (
        <StatusChip
          label={STATE_WORD[run.state]}
          tone={STATE_TONE[run.state] === "default" ? "muted" : (STATE_TONE[run.state] as StatusTone)}
          icon={STATE_ICON[run.state]}
          tab={cell.tab}
          {...(run.state === "failed" && run.error ? { reason: run.error, reasonTitle: "Why it failed" } : {})}
        />
      ),
    },
    { id: "created", label: "Created", align: "end", priority: 3, width: 96, title: (run) => run.created, render: (run) => <CellText tone="muted">{formatAgo(run.created, now)}</CellText> },
  ];
}

export function RunsTable(props: RunsTableProps) {
  const now = useNow();
  const { picked, runsPeriod } = props;
  const period = runsPeriod?.period ?? null;
  const inside = period ? runsInside(props.runs, period, now) : props.runs;
  const { rows, page } = runsPage(inside, props.page);
  const wider = period ? widerPeriod(period, now.getTime()) : null;
  const none =
    period && props.total > 0 ? (
      <EmptyState
        icon="runs"
        title={`No runs in the ${periodSentence(period)}`}
        {...(runsPeriod && wider ? { action: { label: "Widen the period", onPress: () => runsPeriod.onPeriod(wider), variant: "secondary" as const } } : {})}
      >
        <Text tone="muted">{`This alpha has ${plural(props.total, "run")} in all. Widen the period to see more.`}</Text>
      </EmptyState>
    ) : undefined;
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" justify="between" wrap>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="medium">Runs of this alpha</Text>
          <Text size="sm" tone="muted">
            {period ? `${formatCount(inside.length)} of ${formatCount(props.total)} runs, ${periodWords(period)}, newest first` : `${formatCount(props.total)} in all, newest first`}
          </Text>
        </Stack>
        <Stack direction="row" gap={2} align="center" wrap>
          {runsPeriod ? <PeriodPicker value={runsPeriod.period} today={dayOf(now.getTime())} earliest={runsPeriod.earliest} onChange={runsPeriod.onPeriod} /> : null}
          {picked.length > 0 ? <Text size="sm" tone="muted" announce>{`${picked.length} selected`}</Text> : null}
          {picked.length > 0 ? <Button label="Clear" variant="ghost" size="sm" onPress={props.onClearPicks} context="the selected runs" /> : null}
          <Button
            label={picked.length >= 2 ? `Compare ${picked.length} runs` : "Compare"}
            icon="layers"
            variant="secondary"
            size="sm"
            disabled={picked.length < 2}
            onPress={props.onCompare}
          />
        </Stack>
      </Stack>
      {picked.length === 1 ? <Text size="sm" tone="muted">{`Tick one more run to compare. Up to ${COMPARE_LIMIT} runs.`}</Text> : null}
      <DataTable
        label={`Runs of ${props.name}`}
        columns={columns(props, now)}
        rows={rows}
        rowKey={(run) => run.id}
        onOpen={(run) => props.onAddress(runAddress(run.id))}
        openLabel={(run) => `Open run ${run.id}`}
        copyId={(run) => run.id}
        fresh={(run) => props.fresh.has(run.id)}
        selection={{
          selected: picked,
          onToggle: props.onToggle,
          rowLabel: (key) => `Select run ${key}`,
          disabled: (key) => picked.length >= COMPARE_LIMIT && !picked.includes(key),
          onClear: props.onClearPicks,
        }}
        {...(none ? { empty: none } : {})}
        footer={{ page, pageSize: RUNS_PER_PAGE, total: inside.length, onPage: props.onPage, noun: "runs" }}
      />
    </Stack>
  );
}

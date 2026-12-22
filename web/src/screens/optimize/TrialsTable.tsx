import type { ReactNode } from "react";
import {
  CellLine,
  CellText,
  DataTable,
  DetailsPopover,
  EmptyState,
  ListToolbar,
  ParamChips,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type DetailGroup,
} from "../../design/primitives";
import { EMPTY, formatCount, formatRatio, plural } from "../shared/format";
import { humanize } from "./format";
import {
  FIGURES,
  SIDE_WORD,
  TRIAL_PAGE_SIZES,
  columnKey,
  figureOf,
  figureText,
  hasTest,
  paramTexts,
  viewOfTrials,
  type Side,
  type TrialShow,
  type TrialsQuery,
} from "./trials";
import type { Trial } from "./types";

// The trials of one optimization as the one dense table of the app: a row a trial, `<run>#<index>`, its parameters as
// chips, the figures of the test side first and the train side after, a status. The best 5 keep a curve (drawn above the
// table); every trial's details open in a small card. Sort by any figure on its header, Top 5 / Top 20 / All, a search
// over the parameters.

export interface TrialsTableProps {
  label: string;
  trials: readonly Trial[];
  query: TrialsQuery;
  onQuery: (change: Partial<TrialsQuery> | { sortBy: string }) => void;
  /** The trials that came in while the table was open: marked New. */
  fresh?: ReadonlySet<string> | undefined;
  loading?: boolean | undefined;
  slow?: boolean | undefined;
  /** The run is still going: its trials are stored when it ends. */
  running?: boolean | undefined;
  /** The objective key, for the rank's words. */
  objective?: string | undefined;
  /** The trial whose details are open (the gallery and a test). */
  detailsOpen?: string | undefined;
}

const SHOW_OPTIONS: { value: TrialShow; label: string }[] = [
  { value: "top5", label: "Top 5" },
  { value: "top20", label: "Top 20" },
];

const SORT_CHOICES: { value: string; label: string; key: string; asc: boolean }[] = [
  { value: "rank", label: "Rank, best first", key: "rank", asc: true },
  { value: "id", label: "Trial, first tried first", key: "id", asc: true },
  { value: "newest", label: "Trial, newest first", key: "id", asc: false },
  { value: "test_sharpe_ratio", label: "Test Sharpe ratio, highest first", key: "test_sharpe_ratio", asc: false },
  { value: "test_total_return", label: "Test Return, highest first", key: "test_total_return", asc: false },
  { value: "test_max_drawdown", label: "Test MDD, shallowest first", key: "test_max_drawdown", asc: false },
  { value: "train_sharpe_ratio", label: "Train Sharpe ratio, highest first", key: "train_sharpe_ratio", asc: false },
];

const WIDTH: Record<string, number> = { total_return: 92, sharpe_ratio: 118, max_drawdown: 84, win_rate: 100, trades: 92 };
const PRIORITY_TEST: Record<string, 1 | 2> = { total_return: 1, sharpe_ratio: 1, max_drawdown: 2, win_rate: 2, trades: 2 };
const PRIORITY_TRAIN: Record<string, 2 | 3> = { sharpe_ratio: 2, total_return: 3, max_drawdown: 3, win_rate: 3, trades: 3 };

export function trialDetails(trial: Trial, objective: string): { title: string; groups: DetailGroup[] } {
  const side = (which: Side): DetailGroup => ({
    title: which === "test" ? "Test: bars the search did not see" : "Train: bars the search used",
    items: FIGURES.map((figure) => ({ label: figure.label, value: figureText(figureOf(trial, which, figure.key), figure.key) })),
  });
  return {
    title: trial.id,
    groups: [
      { title: "Parameters", items: Object.entries(trial.params).map(([name, value]) => ({ label: name, value: String(value) })) },
      ...(trial.test ? [side("test")] : []),
      side("train"),
      {
        title: "Place",
        items: [
          { label: "Rank", value: trial.rank === null ? EMPTY : `#${trial.rank}` },
          { label: "Ranked by", value: `${humanize(objective)}, train` },
          { label: `${humanize(objective)}, train`, value: formatRatio(trial.objective.train) },
          ...(trial.test ? [{ label: `${humanize(objective)}, test`, value: formatRatio(trial.objective.test) }] : []),
          { label: "Curve", value: trial.curve_run ? "Stored: drawn above" : "No curve stored" },
          ...(trial.error ? [{ label: "Error", value: trial.error }] : []),
        ],
      },
    ],
  };
}

function figureTone(value: number | null, key: string): "muted" | "success" | "danger" | undefined {
  if (value === null) {
    return "muted";
  }
  if (key !== "total_return") {
    return undefined;
  }
  return value > 0 ? "success" : value < 0 ? "danger" : undefined;
}

function statusOf(trial: Trial): ReactNode {
  if (trial.status === "failed") {
    return <StatusChip label="Failed" tone="danger" icon="alert" reason={trial.error ?? undefined} reasonTitle="Why it failed" />;
  }
  if (trial.status === "few-trades") {
    return <StatusChip label="Too few trades" tone="warning" icon="alert" />;
  }
  return trial.curve_run ? <StatusChip label="Curve stored" tone="success" icon="chart" /> : <StatusChip label="No curve stored" tone="muted" icon="circle" />;
}

function columnsOf(props: TrialsTableProps, withTest: boolean): DataColumn<Trial>[] {
  const sides: Side[] = withTest ? ["test", "train"] : ["train"];
  const objective = props.objective ?? "sharpe_ratio";
  const figures = sides.flatMap((side) =>
    FIGURES.map(
      (figure): DataColumn<Trial> => ({
        id: columnKey(side, figure.key),
        label: withTest ? `${SIDE_WORD[side]} ${figure.label}` : figure.label,
        align: "end",
        priority: side === "test" || !withTest ? (PRIORITY_TEST[figure.key] ?? 2) : (PRIORITY_TRAIN[figure.key] ?? 3),
        width: (WIDTH[figure.key] ?? 90) + (withTest ? 0 : -16),
        sortable: true,
        hint: side === "test" ? "Measured on bars the search did not see" : "Measured on the bars the search used",
        render: (trial) => {
          const value = figureOf(trial, side, figure.key);
          return (
            <CellText number tone={figureTone(value, figure.key)}>
              {figureText(value, figure.key)}
            </CellText>
          );
        },
      }),
    ),
  );
  return [
    {
      id: "id",
      label: "Trial",
      priority: 1,
      width: 190,
      sortable: true,
      primary: true,
      hint: "The run and the place of the trial in its grid",
      title: (trial) => trial.id,
      render: (trial, cell) => (
        <CellLine>
          <DetailsPopover mono tab={cell.tab} text={trial.id} {...trialDetails(trial, objective)} defaultOpen={props.detailsOpen === trial.id} />
          {props.fresh?.has(trial.id) ? <StatusChip label="New" tone="info" icon="sparkles" /> : null}
        </CellLine>
      ),
    },
    {
      id: "rank",
      label: "Rank",
      align: "end",
      priority: 1,
      width: 64,
      sortable: true,
      render: (trial) => (
        <CellText number tone={trial.rank === null ? "muted" : undefined} strong={trial.rank !== null && trial.rank <= 5}>
          {trial.rank === null ? EMPTY : `#${trial.rank}`}
        </CellText>
      ),
    },
    {
      id: "params",
      label: "Parameters",
      priority: 1,
      minWidth: 200,
      title: (trial) => paramTexts(trial.params).join(", "),
      render: (trial) => <ParamChips items={paramTexts(trial.params)} />,
    },
    ...figures,
    { id: "status", label: "Status", priority: 2, width: 136, sortable: true, render: statusOf },
  ];
}

export function TrialsTable(props: TrialsTableProps) {
  const { trials, query, onQuery } = props;
  const choice = useColumnChoice("optimize-trials");
  const withTest = hasTest(trials);
  const columns = columnsOf(props, withTest);
  const shown = viewOfTrials(trials, query);
  const wanted = choice.wanted ?? columns.map((column) => column.id);
  const empty: ReactNode =
    trials.length === 0 ? (
      <EmptyState icon="optimize" title={props.running ? "No trial has finished yet" : "No trials"}>
        <Text tone="muted">
          {props.running ? "Each trial appears here as it finishes; the ranking comes when the search ends." : "This optimization stored no trial."}
        </Text>
      </EmptyState>
    ) : (
      <EmptyState icon="search" title="No trials match" action={{ label: "Show all", onPress: () => onQuery({ show: "all", search: "" }), variant: "secondary" }}>
        <Text tone="muted">Change the search, or show all the trials.</Text>
      </EmptyState>
    );
  const sortChoice = SORT_CHOICES.find((candidate) => candidate.key === query.sort.key && candidate.asc === query.sort.asc)?.value;
  const sortOptions = sortChoice
    ? SORT_CHOICES
    : [...SORT_CHOICES, { value: "picked", label: `${columns.find((column) => column.id === query.sort.key)?.label ?? query.sort.key}, ${query.sort.asc ? "lowest" : "highest"} first`, key: query.sort.key, asc: query.sort.asc }];
  return (
    <Stack gap={2}>
      <ListToolbar
        label="Search and filter the trials"
        search={{ label: "Search trials", placeholder: "Search trial id or parameter", value: query.search, onChange: (search) => onQuery({ search }) }}
        filters={{
          fields: [{ id: "show", label: "Show", options: SHOW_OPTIONS, values: query.show === "all" ? [] : [query.show] }],
          onChange: (_field, values) => onQuery({ show: (values[0] as TrialShow | undefined) ?? "all" }),
          onClear: () => onQuery({ show: "all", search: "" }),
        }}
        sort={{
          value: sortChoice ?? "picked",
          options: sortOptions.map(({ value, label }) => ({ value, label })),
          onChange: (value) => {
            const picked = sortOptions.find((candidate) => candidate.value === value);
            if (picked) {
              onQuery({ sort: { key: picked.key, asc: picked.asc } });
            }
          },
        }}
        count={query.show === "all" && query.search === "" ? plural(trials.length, "trial") : `${formatCount(shown.total)} of ${plural(trials.length, "trial")}`}
        columns={{
          items: columns.map((column) => ({ id: column.id, label: column.label, ...(column.id === "id" ? { locked: true } : {}) })),
          visible: wanted,
          noRoom: choice.noRoom,
          onToggle: (id) => choice.toggle(id, columns.map((column) => column.id)),
          onReset: choice.reset,
        }}
      />
      <DataTable
        label={props.label}
        columns={columns}
        rows={shown.rows}
        rowKey={(trial) => trial.id}
        choice={choice}
        loading={props.loading}
        slow={props.slow}
        empty={empty}
        fresh={(trial) => props.fresh?.has(trial.id) === true}
        sort={{ key: query.sort.key, asc: query.sort.asc, onSort: (key) => onQuery({ sortBy: key }) }}
        copyId={(trial) => trial.id}
        footer={
          shown.total > 0
            ? {
                page: query.page,
                pageSize: query.pageSize,
                pageSizes: TRIAL_PAGE_SIZES,
                total: shown.total,
                onPage: (page) => onQuery({ page }),
                onPageSize: (pageSize) => onQuery({ pageSize }),
                noun: "trials",
              }
            : undefined
        }
      />
    </Stack>
  );
}

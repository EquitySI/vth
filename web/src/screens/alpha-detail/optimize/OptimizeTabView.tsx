import type { ReactNode } from "react";
import type { SetupParamRow } from "../../../api/alphas";
import type { ScreenState } from "../../../design/contract/common";
import type { GridMode, OptimizeAlpha, OptimizeOptions, OptimizeRequest } from "../../../design/contract/optimize";
import { Button, Card, CellLink, CellText, DataTable, EmptyState, Notice, Skeleton, Stack, StatusChip, Text, type DataColumn, type StatusTone } from "../../../design/primitives";
import { ErrorNotice } from "../../overview/ErrorNotice";
import { runAddress } from "../../optimize/address";
import { STATE_TONE, STATE_WORD, humanize } from "../../optimize/format";
import { figureOf } from "../../optimize/list";
import type { DraftField, FormModel, ParamField } from "../../optimize/form";
import { figureText } from "../../optimize/trials";
import type { OptimizeRunRow } from "../../optimize/types";
import { useNow } from "../../shared/clock";
import { formatAgo, formatCount, plural } from "../../shared/format";
import { PlacedLine } from "../../workers/placement/PlacementBlock";
import type { PlacementHook } from "../../workers/placement/usePlacement";
import type { TabLocal } from "./optimizeModel";
import { CapDialog, StudioForm } from "./StudioForm";

// The Optimize tab of one alpha (the page of /research/alphas/:name?tab=optimize mounts it): its optimizations, newest
// first, and Run optimize, which opens the settings: the strip of objective, split, profile and Start, the parameters to
// search with the bounds the code declares, the rest of the settings and "Run on". A grid above the cap asks first. The
// optimization started here stays in the tab, under the list; a past one starts again, or fills the settings, from its
// row's menu.

export interface OptimizeLoaded {
  alpha: OptimizeAlpha;
  options: OptimizeOptions;
  /** The parameters as the alpha's code declares them (`alphas setup`). */
  params: SetupParamRow[];
  /** The profile the setup starts with. */
  profile: string | null;
  past: OptimizeRunRow[];
  pastTotal: number;
  /** The optimization whose settings fill the form (`?from=`), and those settings; null when none was asked or read. */
  from: string | null;
  prefill: OptimizeRequest | null;
}

export interface OptimizeHandlers {
  onField: (field: DraftField, value: string) => void;
  onParam: (name: string, field: ParamField, value: string) => void;
  onMode: (name: string, mode: GridMode) => void;
  onToggleStudio: () => void;
  onStart: () => void;
  onRunCapped: () => void;
  onCloseCap: () => void;
  /** Start a past optimization again with its own settings. */
  onStartAgain: (id: string) => void;
  /** Fill the settings with a past optimization's, to change them before Start. */
  onChangeSettings: (id: string) => void;
}

export interface OptimizeTabViewProps {
  name: string;
  state: ScreenState<OptimizeLoaded>;
  model: FormModel | null;
  local: TabLocal;
  on: OptimizeHandlers | null;
  /** The optimization started here, as its run panel. */
  run: ReactNode;
  /** "Run on" and where the optimization went. */
  placement?: PlacementHook | null | undefined;
  onRetry: () => void;
  onOpen: (address: string) => void;
}

export function OptimizeTabView(props: OptimizeTabViewProps) {
  const { state, name, onRetry, onOpen, model, on } = props;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Card title={`Optimize runs of ${name}`}>
          <Skeleton label="Loading the optimizations of this alpha" shape="table" rows={3} slow={state.slow} />
        </Card>
        <Card title="Settings">
          <Skeleton label="Loading the settings" shape="rows" rows={3} />
        </Card>
      </Stack>
    );
  }
  if (!state.data || !model || !on) {
    if (state.error?.code === "NOT_FOUND") {
      return (
        <EmptyState icon="flask" title="This alpha cannot be optimized" action={{ label: "Open the alphas", onPress: () => onOpen("/research/alphas"), variant: "secondary" }}>
          <Text tone="muted">{`${name} does not load, or it is not in the library. Open its code to fix it.`}</Text>
        </EmptyState>
      );
    }
    return (
      <ErrorNotice
        title="The optimizations of this alpha did not load"
        error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
        onRetry={onRetry}
      />
    );
  }
  return <Loaded {...props} loaded={state.data} model={model} on={on} />;
}

const STATUS_ICON = { running: "play", succeeded: "check", failed: "alert", cancelled: "stop" } as const;

function pastColumns(onOpen: (address: string) => void, now: Date): DataColumn<OptimizeRunRow>[] {
  return [
    {
      id: "id",
      label: "Run",
      priority: 1,
      width: 124,
      primary: true,
      title: (row) => row.id,
      render: (row, cell) => (
        <CellLink mono tab={cell.tab} label={`${row.id}, open its trials`} onPress={() => onOpen(runAddress(row.id))}>
          {row.id}
        </CellLink>
      ),
    },
    { id: "started", label: "Started", align: "end", priority: 1, width: 96, title: (row) => row.started, render: (row) => <CellText tone="muted">{formatAgo(row.started, now)}</CellText> },
    { id: "objective", label: "Objective", priority: 2, width: 140, render: (row) => <CellText tone="muted">{humanize(row.objective)}</CellText> },
    {
      id: "sharpe",
      label: "Best Sharpe ratio",
      align: "end",
      priority: 1,
      width: 130,
      hint: "Of the best trial, on bars the search did not see; on the train side when the split is off",
      render: (row) => {
        const value = figureOf(row, "test", "sharpe_ratio") ?? figureOf(row, "train", "sharpe_ratio");
        return <CellText number tone={value === null ? "muted" : undefined}>{figureText(value, "sharpe_ratio")}</CellText>;
      },
    },
    { id: "trials", label: "Trials", align: "end", priority: 2, width: 72, render: (row) => <CellText number>{row.trials === null ? "-" : formatCount(row.trials)}</CellText> },
    {
      id: "state",
      label: "Status",
      priority: 1,
      width: 150,
      render: (row, cell) => (
        <StatusChip
          label={STATE_WORD[row.state]}
          tone={STATE_TONE[row.state] === "default" ? "muted" : (STATE_TONE[row.state] as StatusTone)}
          icon={STATUS_ICON[row.state]}
          tab={cell.tab}
          {...(row.state === "failed" && row.error ? { reason: row.error, reasonTitle: "Why it failed" } : {})}
        />
      ),
    },
  ];
}

function Loaded(props: OptimizeTabViewProps & { loaded: OptimizeLoaded; model: FormModel; on: OptimizeHandlers }) {
  const { loaded, local, model, name, on, onOpen } = props;
  const now = useNow();
  const { past } = loaded;
  return (
    <Stack gap={3}>
      <Card
        title={`Optimize runs of ${name}`}
        actions={
          <Stack direction="row" gap={2} align="center" wrap>
            {loaded.pastTotal > past.length ? (
              <Button label={`All ${formatCount(loaded.pastTotal)} runs`} variant="link" size="sm" onPress={() => onOpen(`/research/optimize?alpha=${encodeURIComponent(name)}&period=all`)} />
            ) : null}
            <Button label="Run optimize" icon="play" variant={local.studioOpen ? "secondary" : "primary"} size="sm" pressed={local.studioOpen} onPress={on.onToggleStudio} />
          </Stack>
        }
      >
        <Stack gap={2}>
          {past.length === 0 ? (
            <Text tone="muted">No optimization of this alpha yet. Run optimize searches its parameters on a grid and keeps every trial.</Text>
          ) : (
            <DataTable
              label={`Optimize runs of ${name}`}
              columns={pastColumns(onOpen, now)}
              rows={past}
              rowKey={(row) => row.id}
              onOpen={(row) => onOpen(runAddress(row.id))}
              openLabel={(row) => `Open optimization ${row.id}`}
              current={local.currentId}
              rowMenu={() => [
                {
                  id: "verbs",
                  items: [
                    { id: "again", label: "Start again", icon: "refresh", disabled: local.rereading !== null || model.starting },
                    { id: "change", label: "Change settings", icon: "sliders", disabled: local.rereading !== null },
                  ],
                },
              ]}
              onRowAction={(row, action) => (action === "again" ? on.onStartAgain(row.id) : on.onChangeSettings(row.id))}
              copyId={(row) => row.id}
            />
          )}
          {local.rereadFailed ? (
            <Notice tone="danger" title="The settings of that optimization did not load">
              {`${local.rereadFailed} The settings are as they were.`}
            </Notice>
          ) : null}
          <Text size="sm" tone="muted">{`${plural(loaded.pastTotal, "run")} of this alpha, newest first.`}</Text>
        </Stack>
      </Card>
      {local.studioOpen ? (
        <Card title="Settings">
          <Stack gap={3}>
            {loaded.from ? (
              <Notice tone="info" title={`Settings of ${loaded.from}`}>
                These are the settings of that optimization. Change what you need and start again; the old one stays as it is.
              </Notice>
            ) : null}
            <StudioForm params={loaded.params} options={loaded.options} model={model} on={on} placement={props.placement} />
          </Stack>
        </Card>
      ) : null}
      {props.placement ? <PlacedLine model={props.placement.model} on={props.placement.on} ended={local.currentEnded} /> : null}
      {props.run}
      {local.capAsk !== null ? <CapDialog trials={local.capAsk} onChange={on.onCloseCap} onRun={on.onRunCapped} /> : null}
    </Stack>
  );
}

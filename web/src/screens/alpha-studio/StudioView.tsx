import type { ReactNode } from "react";
import type { CompareResult, Problem, StudioRun, ValidateResult } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import type { Universe } from "../../design/contract/universe";
import {
  Badge,
  Button,
  Card,
  CodeView,
  Columns,
  Dialog,
  KeyValue,
  Notice,
  ProgressBar,
  Select,
  Skeleton,
  Spinner,
  Stack,
  Steps,
  Table,
  Tabs,
  Text,
  TextField,
  Toolbar,
  type Column,
  type StepItem,
} from "../../design/primitives";
import { RiskPanel, riskBody } from "../../components/RiskPanel";
import { formatDefault } from "../alphas/format";
import { ErrorText, MetricStats } from "../alphas/parts";
import { formatCount, plural } from "../shared/format";
import { Missing, UniversePicker } from "../universe-shared/UniversePicker";
import { datasetsLine, filterWords, resolveUniverse } from "../universe-shared/resolve";
import { StudioEditor } from "./StudioEditor";
import { Frame } from "./StudioFrame";
import {
  PROBLEM_PAGE,
  errorCount,
  formErrors,
  formOf,
  runBlock,
  visibleProblems,
  warningCount,
  type StudioLocal,
  type StudioModel,
  type StudioNotice,
  type StudioTab,
} from "./studioModel";

// S-07: Alpha Studio (Spec 16 section 18.7), PC only. The file of one alpha as code with line numbers and the marks
// of Lint in its gutter, Save, Lint, Validate and Run backtest, the run setup beside it, and what the checks
// and the run said under it. The code area shows the file and does not change it: this design draws the
// states a person reaches by editing (unsaved, errors, a look-ahead) from the data.

export interface StudioViewProps {
  /** The alpha asked for: the title while the file is read. */
  name: string;
  state: ScreenState<StudioModel>;
  local: StudioLocal;
  onTab: (tab: StudioTab) => void;
  onMoreProblems: () => void;
  onChooseLine: (line: number) => void;
  /** A key in the editor: the text typed so far. */
  onText: (text: string) => void;
  /** The dataset of an alpha with no universe. */
  onDataset: (value: string) => void;
  /** Open "Change data", or change the choice in it. */
  onPickData: (value: Universe) => void;
  onCloseData: () => void;
  onUseData: (value: Universe) => void;
  onProfile: (value: string) => void;
  onCapital: (value: string) => void;
  onParam: (name: string, value: string) => void;
  onSave: () => void;
  onLint: () => void;
  onValidate: () => void;
  onRun: () => void;
  onRisk: (value: Record<string, string>) => void;
  onCompare: () => void;
  onAskDiscard: () => void;
  onConfirmDiscard: () => void;
  onCancelDiscard: () => void;
  onClearNotice: () => void;
  /** Read the file again. */
  onRetry: () => void;
  /** Go to an address of this app: the library, the run, New alpha. */
  onAddress: (address: string) => void;
  /** The Code tab of the alpha page: the page holds the title, so the Studio draws its content only. */
  embedded?: boolean | undefined;
}

export function StudioView(props: StudioViewProps) {
  const { name, state, onRetry } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Frame embedded={props.embedded} title={name} subtitle="Opening the file">
        <Columns
          ratio="2:1"
          main={
            <Stack gap={3}>
              <Skeleton label="Opening the editor" slow={state.slow} shape="code" rows={12} />
              <Skeleton label="Loading the checks" shape="rows" rows={3} />
            </Stack>
          }
          side={<Skeleton label="Loading the run setup" shape="rows" rows={5} />}
        />
      </Frame>
    );
  }
  if ((state.status === "error" && !data) || !data) {
    const missing = state.error?.code === "ALPHA_NOT_FOUND";
    return (
      <Frame embedded={props.embedded} title={name}>
        <Notice
          tone={missing ? "warning" : "danger"}
          title={missing ? `There is no file for ${name}` : `${name} did not open`}
          action={missing ? { label: "Back to the library", onPress: () => props.onAddress("/research/alphas") } : { label: "Try again", onPress: onRetry }}
          secondaryAction={missing ? { label: "New alpha", onPress: () => props.onAddress("/research/alphas/new"), variant: "secondary" } : undefined}
        >
          <ErrorText error={state.error} />
        </Notice>
      </Frame>
    );
  }
  // Unsaved: what was typed differs from the file as it is on disk. The editor holds the text; this only compares it.
  const dirty = props.local.text !== null && props.local.text !== data.view.code;
  const model = { ...data, view: { ...data.view, dirty } };
  return <Studio {...props} model={model} refreshing={state.stale && !state.error} />;
}

function Studio(props: StudioViewProps & { model: StudioModel; refreshing: boolean }) {
  const { model, local } = props;
  const { view } = model;
  return (
    <Frame
      embedded={props.embedded}
      title={view.alpha}
      subtitle={`alphas/${view.alpha}.py${view.source_hash ? `, version ${view.source_hash}` : ""}`}
      aside={
        <>
          {props.refreshing ? <Spinner label="Reading the file" /> : null}
          {view.dirty ? <Badge label="Unsaved changes" tone="warning" dot announce /> : <Badge label="Saved" tone="success" dot announce />}
        </>
      }
    >
      <Notices {...props} />
      <Columns ratio="2:1" main={<Editor {...props} />} side={<Setup {...props} />} />
      {local.picking ? <DataDialog {...props} picking={local.picking} /> : null}
      {local.confirmDiscard ? (
        <Dialog
          title="Discard your changes?"
          tone="danger"
          icon="trash"
          onClose={props.onCancelDiscard}
          actions={
            <>
              <Button label="Cancel" variant="secondary" onPress={props.onCancelDiscard} />
              <Button label="Discard changes" variant="danger" onPress={props.onConfirmDiscard} />
            </>
          }
        >
          <Text>The code goes back to the file as it is on disk. What you changed here is lost. It cannot be undone.</Text>
        </Dialog>
      ) : null}
    </Frame>
  );
}

const CALL_WORD = { lint: "Lint", validate: "Validate", save: "Save", run: "Run backtest", data: "Change data", compare: "Compare with risk controls" } as const;

function Notices(props: StudioViewProps & { model: StudioModel }) {
  const { notice } = props.local;
  if (!notice) {
    return null;
  }
  return <NoticeBox notice={notice} {...props} />;
}

function NoticeBox({ notice, model, onClearNotice, onRetry }: StudioViewProps & { model: StudioModel; notice: StudioNotice }) {
  if (notice.kind === "saved") {
    return (
      <Notice tone="success" title={`Saved alphas/${model.view.alpha}.py`} action={{ label: "Dismiss", onPress: onClearNotice, variant: "ghost" }}>
        {`The file on disk is this version now${model.view.source_hash ? ` (${model.view.source_hash})` : ""}.`}
      </Notice>
    );
  }
  if (notice.kind === "conflict") {
    return (
      <Notice
        tone="warning"
        title="The file changed on disk"
        action={{ label: "Reload the file", onPress: onRetry }}
        secondaryAction={{ label: "Keep my version", onPress: onClearNotice, variant: "secondary" }}
      >
        {notice.message}
      </Notice>
    );
  }
  return (
    <Notice tone="danger" title={`${CALL_WORD[notice.what]} did not finish`} action={{ label: "Dismiss", onPress: onClearNotice, variant: "secondary" }}>
      <ErrorText error={notice.error} />
    </Notice>
  );
}

function Editor(props: StudioViewProps & { model: StudioModel }) {
  const { model, local } = props;
  const { view } = model;
  const form = formOf(view, local.form);
  const blocked = runBlock(view, form, local.busy);
  const failure = view.run.state === "failed" ? view.run.error : null;
  return (
    <Stack gap={3}>
      <Stack gap={2}>
        <Toolbar
          label="Alpha Studio actions"
          start={
            <>
              <Button label="Save" icon="file" variant="secondary" disabled={!view.dirty} busy={local.busy.save} onPress={props.onSave} />
              {view.dirty ? <Button label="Discard changes" variant="ghost" onPress={props.onAskDiscard} /> : null}
            </>
          }
          end={
            <>
              <Button label="Lint" icon="search" variant="secondary" busy={local.busy.lint} onPress={props.onLint} />
              <Button label="Validate" icon="shield" variant="secondary" busy={local.busy.validate} onPress={props.onValidate} />
              <Button label="Run backtest" icon="play" disabled={blocked !== null} busy={local.busy.run} onPress={props.onRun} />
            </>
          }
        />
        {blocked !== null && view.run.state !== "running" ? <Text size="sm" tone="warning">{`Run backtest is off. ${blocked}`}</Text> : null}
      </Stack>
      <StudioEditor
        label={`Code of ${view.alpha}`}
        loaded={model.loaded}
        generation={model.generation}
        problems={view.problems}
        chosenLine={local.chosenLine}
        dataset={view.universe === null ? form.dataset || null : `data_${view.alpha}`}
        onText={props.onText}
        onSave={props.onSave}
        onRun={props.onRun}
      />
      {failure ? (
        <Notice tone="danger" title="The backtest failed">
          <Stack gap={1}>
            <Text>{failure.message}</Text>
            {failure.command ? <FetchCommand command={failure.command} onAddress={props.onAddress} /> : null}
            <Text size="sm" tone="muted">Your code is kept. Change the setup or the data and run again.</Text>
          </Stack>
        </Notice>
      ) : null}
      <Checks {...props} />
    </Stack>
  );
}

/** The command that fetches a symbol the run needs (`data download --id ID` or `data refresh ID`), shown as it is, with a button
 * that opens the dataset in the list, where its Download or Refresh is. */
function FetchCommand({ command, onAddress }: { command: string; onAddress: (address: string) => void }) {
  const id = command.split(/\s+/).pop() ?? "";
  const word = command.startsWith("data refresh") ? "Refresh" : "Download";
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text variant="mono" size="sm" tone="muted">{`Command: vth ${command}`}</Text>
      <Button label={`${word} ${id}`} variant="link" size="sm" onPress={() => onAddress(`/research/datasets?q=${encodeURIComponent(id)}`)} />
    </Stack>
  );
}

function Checks(props: StudioViewProps & { model: StudioModel }) {
  const { model, local } = props;
  const { view } = model;
  const problems = view.problems.length;
  return (
    <Tabs
      label="Checks and results"
      tabs={[
        { id: "problems", label: "Problems", count: problems },
        { id: "validate", label: "Validate" },
        { id: "output", label: "Output" },
        { id: "result", label: "Result" },
      ]}
      active={local.tab}
      onSelect={(id) => props.onTab(id === "validate" || id === "output" || id === "result" ? id : "problems")}
    >
      {local.tab === "problems" ? (
        <Problems {...props} />
      ) : local.tab === "validate" ? (
        <Validate result={model.validate} busy={local.busy.validate} />
      ) : local.tab === "output" ? (
        <Output run={view.run} />
      ) : (
        local.compare ? <CompareTable result={local.compare} /> : <Result run={view.run} onAddress={props.onAddress} />
      )}
    </Tabs>
  );
}

function Problems(props: StudioViewProps & { model: StudioModel }) {
  const { model, local } = props;
  const all = model.view.problems;
  if (all.length === 0) {
    return <Text tone="muted">No problems in this version of the file. Lint found no banned import or call and no unused value.</Text>;
  }
  const { rows, total } = visibleProblems(all, local.problemPages);
  const errors = errorCount(all);
  const warnings = warningCount(all);
  const columns: Column<Problem>[] = [
    {
      key: "line",
      header: "Line",
      primary: true,
      cell: (problem) => <Text variant="mono" weight="medium" nowrap>{`${problem.line}:${problem.column}`}</Text>,
    },
    {
      key: "severity",
      header: "Kind",
      cell: (problem) => <Badge label={problem.severity === "error" ? "Error" : "Warning"} tone={problem.severity === "error" ? "danger" : "warning"} icon="alert" />,
    },
    { key: "message", header: "Message", cell: (problem) => <Text>{problem.message}</Text> },
    {
      key: "code",
      header: "Rule",
      optional: true,
      cell: (problem) => <Text variant="mono" size="sm" tone="muted">{problem.code ?? "-"}</Text>,
    },
  ];
  const remaining = total - rows.length;
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        {`${errors > 0 ? plural(errors, "error") : "No errors"} and ${warnings > 0 ? plural(warnings, "warning") : "no warnings"}.${errors > 0 ? " An error blocks Run backtest." : ""}`}
      </Text>
      <Table
        label="Problems"
        columns={columns}
        rows={rows}
        rowKey={(problem) => `${problem.line}:${problem.column}:${problem.code ?? ""}:${problem.message}`}
        onOpen={(problem) => props.onChooseLine(problem.line)}
        openLabel={(problem) => `Show line ${problem.line} in the code`}
        dense
      />
      {remaining > 0 ? (
        <Stack gap={2}>
          <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(rows.length)} of ${plural(total, "problem")}`}</Text>
          <Button label={`Show ${formatCount(Math.min(PROBLEM_PAGE, remaining))} more`} variant="secondary" fill onPress={props.onMoreProblems} />
        </Stack>
      ) : null}
    </Stack>
  );
}

function Validate({ result, busy }: { result: ValidateResult | null; busy: boolean }) {
  if (busy && result === null) {
    return <Skeleton label="Validating the alpha" shape="rows" rows={4} />;
  }
  if (result === null) {
    return (
      <Text tone="muted">
        Validate checks the imports, the signature, the output, a look-ahead and the lookback. Press Validate to run it on this version of the file.
      </Text>
    );
  }
  const steps: StepItem[] = result.steps.map((step) => ({
    id: step.id,
    label: step.label,
    state: step.state,
    ...(step.state === "failed" && step.message ? { error: step.message } : {}),
  }));
  const measured = [
    result.prefix_bars_tested === null ? null : { label: "Bars tested for look-ahead", value: formatCount(result.prefix_bars_tested) },
    result.prefix_mismatches === null ? null : { label: "Bars that differ", value: formatCount(result.prefix_mismatches) },
    result.lookback_declared === null ? null : { label: "Lookback declared", value: `${formatCount(result.lookback_declared)}\u00A0bars` },
    result.lookback_measured === null ? null : { label: "Lookback measured", value: `${formatCount(result.lookback_measured)}\u00A0bars` },
    result.rows_checked === null ? null : { label: "Rows checked", value: formatCount(result.rows_checked) },
  ].filter((item) => item !== null);
  return (
    <Stack gap={3}>
      <Notice tone={result.ok ? "success" : "danger"} title={result.ok ? "Validation passed" : "Validation failed"}>
        {result.message}
      </Notice>
      <Steps label="Validation checks" steps={steps} />
      {measured.length > 0 ? <KeyValue items={measured} /> : null}
    </Stack>
  );
}

function Output({ run }: { run: StudioRun }) {
  if (run.output.length === 0) {
    return <Text tone="muted">Nothing yet. The lines of a backtest appear here as it runs.</Text>;
  }
  return (
    <Stack gap={2}>
      <CodeView label="Output of the backtest" code={run.output.join("\n")} visibleLines={10} plain />
      {run.state === "running" ? <Text size="sm" tone="muted" announce>{`Running, ${run.percent} % done.`}</Text> : null}
    </Stack>
  );
}

const COMPARE_KEYS = ["total_return", "cagr", "sharpe_ratio", "max_drawdown", "trades"];
const COMPARE_PERCENT = new Set(["total_return", "cagr", "max_drawdown"]);

/** The same setup raw, with the risk controls and as a benchmark, one column each. */
function CompareTable({ result }: { result: CompareResult }) {
  const names = Object.keys(result.variants);
  const show = (key: string, value: number | null | undefined) =>
    value === null || value === undefined ? "-" : COMPARE_PERCENT.has(key) ? `${(value * 100).toFixed(2)}%` : Number(value).toLocaleString(undefined, { maximumFractionDigits: 3 });
  const rows = [...COMPARE_KEYS, "risk events"];
  const columns: Column<string>[] = [
    { key: "metric", header: "Metric", primary: true, cell: (key) => <Text>{key}</Text> },
    ...names.map((name) => ({
      key: name,
      header: name,
      cell: (key: string) => {
        const variant = result.variants[name];
        return <Text variant="number">{key === "risk events" ? String(variant?.events.length ?? 0) : show(key, variant?.metrics[key])}</Text>;
      },
    })),
  ];
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">{`Compared with the benchmark ${result.benchmark}. No run is saved.`}</Text>
      <Table label="Raw, managed and benchmark" columns={columns} rows={rows} rowKey={(key) => key} dense />
    </Stack>
  );
}

function Result({ run, onAddress }: { run: StudioRun; onAddress: (address: string) => void }): ReactNode {
  switch (run.state) {
    case "idle":
      return <Text tone="muted">No backtest of this file in this session. Run backtest shows its metrics here.</Text>;
    case "running":
      return (
        <Stack gap={2}>
          <ProgressBar label="Progress of the backtest" value={run.percent / 100} />
          <Text variant="number">{`${run.percent} %`}</Text>
        </Stack>
      );
    case "failed":
      return <Text tone="muted">The backtest failed, so there is no result. The message is under the code.</Text>;
    case "cancelled":
      return <Text tone="muted">The backtest was cancelled before it ended.</Text>;
    case "succeeded":
      return (
        <Stack gap={3}>
          <MetricStats label="Result of this backtest" metrics={run.metrics} />
          {run.run_id ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Text size="sm" tone="muted">{`Saved as run ${run.run_id}.`}</Text>
              <Button label={`Open run ${run.run_id}`} variant="link" size="sm" onPress={() => onAddress(`/research/runs/${run.run_id}`)} />
            </Stack>
          ) : null}
        </Stack>
      );
  }
}

function Setup(props: StudioViewProps & { model: StudioModel }) {
  const { model, local } = props;
  const { view, options } = model;
  const form = formOf(view, local.form);
  const errors = formErrors(view, form);
  const running = view.run.state === "running";
  return (
    <Stack gap={3}>
      <Card title="Run setup">
        <Stack gap={3}>
          <Data {...props} running={running} />
          {view.universe === null && view.own_data === null ? (
            <Select
              label="Dataset"
              value={form.dataset}
              options={options.datasets.map((value) => ({ value, label: value }))}
              placeholder="Choose a dataset"
              onChange={props.onDataset}
              disabled={running}
              {...(errors["data"] ? { error: errors["data"] } : {})}
            />
          ) : null}
          <Select
            label="Profile"
            value={form.profile}
            options={options.profiles.map((value) => ({ value, label: value }))}
            placeholder={options.profiles.length === 0 ? "No profile fits" : "Choose a profile"}
            onChange={props.onProfile}
            disabled={running}
            {...(errors["profile"] ? { error: errors["profile"] } : {})}
          />
          <TextField
            label="Capital"
            inputMode="decimal"
            value={form.capital}
            suffix={view.currency}
            onChange={props.onCapital}
            hint="The starting capital of the backtest."
            {...(errors["capital"] ? { error: errors["capital"] } : {})}
            disabled={running}
          />
          {view.param_specs.map((spec) => {
            const error = errors[`param:${spec.name}`];
            const choices = spec.choices?.map((choice) => formatDefault({ type: spec.type, default: choice })) ?? (spec.type === "bool" ? ["true", "false"] : null);
            return choices ? (
              <Select
                key={spec.name}
                label={spec.name}
                value={form.params[spec.name] ?? ""}
                options={choices.map((choice) => ({ value: choice.replace(/^"|"$/g, ""), label: choice }))}
                onChange={(value) => props.onParam(spec.name, value)}
                hint={`${spec.type}, default ${formatDefault(spec)}`}
                disabled={running}
              />
            ) : (
              <TextField
                key={spec.name}
                label={spec.name}
                mono
                value={form.params[spec.name] ?? ""}
                onChange={(value) => props.onParam(spec.name, value)}
                hint={`${spec.type}, default ${formatDefault(spec)}`}
                {...(error ? { error } : {})}
                disabled={running}
              />
            );
          })}
        </Stack>
      </Card>
      <Card title="Risk">
        <Stack gap={2}>
          <RiskPanel value={local.risk} onChange={props.onRisk} />
          <Button
            label="Compare with risk controls"
            variant="secondary"
            fill
            disabled={running || Object.keys(riskBody(local.risk)).length === 0 || Object.keys(errors).length > 0}
            busy={local.busy.compare}
            onPress={props.onCompare}
          />
          <Text size="sm" tone="muted">Runs the setup raw, with the controls and as a benchmark. It saves no run.</Text>
        </Stack>
      </Card>
      <Card title="Run">
        <Stack gap={2}>
          <RunLine run={view.run} />
        </Stack>
      </Card>
    </Stack>
  );
}

/** The data of the alpha in two lines, and the way to change it: its universe (D-131), or the recipe it builds its own panel from. */
function Data({ model, running, onPickData, onAddress }: StudioViewProps & { model: StudioModel; running: boolean }) {
  const { universe, own_data: own, dirty } = model.view;
  if (universe === null) {
    return (
      <Stack gap={1}>
        <Text weight="medium">Data</Text>
        {own === null ? (
          <Text size="sm" tone="muted">This alpha has no data of its own. It reads the dataset chosen below.</Text>
        ) : (
          <>
            <Text variant="mono" size="sm">{own}</Text>
            <Text size="sm" tone="muted">The data is the alpha's own: its df is built from the data recipe in the file.</Text>
          </>
        )}
      </Stack>
    );
  }
  const resolved = resolveUniverse(universe, model.markets);
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="center" justify="between" wrap>
        <Text weight="medium">Data</Text>
        <Button label="Change data" variant="secondary" size="sm" popup="dialog" disabled={running || dirty} onPress={() => onPickData(universe)} />
      </Stack>
      <Text variant="mono" size="sm">{datasetsLine(universe)}</Text>
      <Text size="sm" tone="muted">{`${plural(resolved.chosen.length, "symbol")}. ${filterWords(universe)}.`}</Text>
      {dirty ? <Text size="sm" tone="muted">Save or discard your changes to the code first: Change data rewrites the file.</Text> : null}
      <Missing resolved={resolved} onAddress={onAddress} />
    </Stack>
  );
}

function DataDialog({ model, local, picking, onPickData, onCloseData, onUseData, onAddress }: StudioViewProps & { model: StudioModel; picking: Universe }) {
  const none = resolveUniverse(picking, model.markets).chosen.length === 0;
  return (
    <Dialog
      title={`Data of ${model.view.alpha}`}
      icon="layers"
      size="wide"
      onClose={onCloseData}
      dismissible={!local.busy.data}
      note={none ? <Text size="sm" tone="warning">Choose at least one symbol.</Text> : undefined}
      actions={
        <>
          <Button label="Cancel" variant="secondary" disabled={local.busy.data} onPress={onCloseData} />
          <Button label="Use this data" disabled={none || local.busy.data} busy={local.busy.data} onPress={() => onUseData(picking)} />
        </>
      }
    >
      <UniversePicker markets={model.markets} value={picking} onChange={onPickData} onAddress={onAddress} />
    </Dialog>
  );
}

function RunLine({ run }: { run: StudioRun }) {
  const word = { idle: "No run yet", running: "Running", succeeded: "Succeeded", failed: "Failed", cancelled: "Cancelled" }[run.state];
  const tone = { idle: "muted", running: "info", succeeded: "success", failed: "danger", cancelled: "muted" }[run.state] as "muted" | "info" | "success" | "danger";
  return (
    <Stack gap={2}>
      <Stack direction="row" align="center">
        <Badge label={word} tone={tone} dot announce />
      </Stack>
      {run.state === "running" ? (
        <Stack direction="row" gap={2} align="center">
          <ProgressBar label="Progress of the run" value={run.percent / 100} />
          <Text variant="number" size="sm">{`${run.percent} %`}</Text>
        </Stack>
      ) : null}
      {run.run_id ? <Text variant="mono" size="sm" tone="muted">{run.run_id}</Text> : null}
      {run.state === "idle" ? <Text size="sm" tone="muted">Run backtest starts one with this setup.</Text> : null}
    </Stack>
  );
}

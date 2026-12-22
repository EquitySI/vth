import type { SetupParamRow } from "../../../api/alphas";
import { TRIAL_CAP } from "../../../api/research";
import type { GridMode, OptimizeOptions, SplitMode } from "../../../design/contract/optimize";
import { Badge, Button, DenseTable, Dialog, Grid, Notice, Segmented, Select, Stack, Text, TextField, type DenseColumn } from "../../../design/primitives";
import { formatValuesPreview, humanize, softWrap } from "../../optimize/format";
import { countText, narrowHint, problemsOf, startState, valuesOfParam, type FormModel, type ParamDraft, type ParamField } from "../../optimize/form";
import { formatCount, plural } from "../../shared/format";
import { PlacementBlock } from "../../workers/placement/PlacementBlock";
import type { PlacementHook } from "../../workers/placement/usePlacement";
import { declaredText } from "./optimizeModel";
import type { OptimizeHandlers } from "./OptimizeTabView";

// The settings of an optimization of one alpha, in its Optimize tab: one strip (objective, train and test split, profile,
// the size of the grid, Start), the parameters with the bounds the code declares, and the rest of the settings under
// them. The same parameters and bounds as the Setup tab; here each one is searched, not set.

export interface StudioFormProps {
  params: readonly SetupParamRow[];
  options: OptimizeOptions;
  model: FormModel;
  on: OptimizeHandlers;
  /** "Run on": where the optimization runs. None: no control, it runs on this computer. */
  placement?: PlacementHook | null | undefined;
}

const MODES: { value: GridMode; label: string }[] = [
  { value: "fixed", label: "Fixed" },
  { value: "list", label: "List" },
  { value: "range", label: "Range" },
];

const SPLITS: { value: SplitMode; label: string }[] = [
  { value: "fraction", label: "Share" },
  { value: "date", label: "Date" },
  { value: "off", label: "Off" },
];

const TRUE_FALSE = ["true", "false"].map((value) => ({ value, label: value }));

function sentence(text: string): string {
  const first = `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
  return /[.!?]$/.test(first) ? first : `${first}.`;
}

export function StudioForm({ params, options, model, on, placement }: StudioFormProps) {
  const { draft, preview } = model;
  const problems = problemsOf(draft);
  const checked = startState(model);
  const blocked = checked.enabled ? (placement?.view.blocked ?? null) : null;
  const start = blocked ? { enabled: false, reason: blocked } : checked;
  const where = placement?.view.where ?? "this computer";
  const refusal = preview.kind === "refused" ? preview : null;
  const hint = refusal?.field === "grid" ? narrowHint(draft) : null;
  return (
    <Stack gap={3}>
      {model.failure ? (
        <Notice tone="danger" title="The optimization did not start" action={{ label: "Try again", onPress: on.onStart }}>
          {`${model.failure} Nothing was started; your settings are as you left them.`}
        </Notice>
      ) : null}
      {refusal?.field === "other" ? (
        <Notice tone="danger" title="The settings could not be checked">
          {refusal.message}
        </Notice>
      ) : null}
      <Stack direction="row" gap={3} align="end" wrap>
        <Select
          label="Objective"
          inline
          value={draft.objective}
          options={options.objectives.map((entry) => ({ value: entry.key, label: humanize(entry.key), detail: entry.description }))}
          onChange={(value) => on.onField("objective", value)}
        />
        <Segmented label="Train and test split" value={draft.splitMode} options={SPLITS} size="sm" onChange={(value) => on.onField("splitMode", value)} />
        {draft.splitMode === "fraction" ? (
          <TextField compact label="Train share" mono inputMode="decimal" placeholder="0.7" value={draft.trainShare} error={problems.trainShare} onChange={(value) => on.onField("trainShare", value)} />
        ) : null}
        {draft.splitMode === "date" ? (
          <TextField compact label="Train before" mono placeholder="YYYY-MM-DD" value={draft.splitDate} error={problems.splitDate} onChange={(value) => on.onField("splitDate", value)} />
        ) : null}
        {draft.splitMode === "off" ? <Badge label="In-sample only" tone="warning" icon="alert" /> : null}
        <Select label="Profile" inline value={draft.profile} options={options.profiles.map((value) => ({ value, label: value }))} onChange={(value) => on.onField("profile", value)} />
        <Text size="sm" tone={refusal ? "danger" : "muted"} variant="number" announce>
          {countText(model)}
        </Text>
        <Button label="Start" icon="play" variant="primary" disabled={!start.enabled} busy={model.starting} onPress={on.onStart} />
      </Stack>
      <Text size="sm" tone="muted" announce={start.reason !== null}>
        {start.reason ?? `It runs on ${where}. A grid of more than ${plural(TRIAL_CAP, "trial")} asks first.`}
      </Text>
      {placement ? <PlacementBlock model={placement.model} view={placement.view} on={placement.on} inline /> : null}
      {refusal?.field === "grid" ? (
        <Notice tone="danger" title="This grid is too large">
          {[sentence(refusal.message), hint].filter((line) => line !== null).join(" ")}
        </Notice>
      ) : null}
      <GridEditor params={params} model={model} on={on} problems={problems} />
      <Grid min={170} gap={3}>
        <TextField
          label="Constraint"
          mono
          value={draft.constraint}
          placeholder={draft.params[0] && draft.params[1] ? `${draft.params[0].name} < ${draft.params[1].name}` : "none"}
          hint="Optional. Keeps only the combinations where it is true."
          error={refusal?.field === "constraint" ? refusal.message : undefined}
          onChange={(value) => on.onField("constraint", value)}
        />
        <TextField label="Period from" mono value={draft.start} error={problems.start} onChange={(value) => on.onField("start", value)} />
        <TextField label="Period to" mono value={draft.end} error={problems.end} onChange={(value) => on.onField("end", value)} />
        <TextField label="Minimum trades" mono inputMode="numeric" value={draft.minTrades} error={problems.minTrades} hint="Fewer: tried, not ranked" onChange={(value) => on.onField("minTrades", value)} />
        <TextField label="Max combinations" mono inputMode="numeric" value={draft.maxCombos} error={problems.maxCombos} hint="Refused above this" onChange={(value) => on.onField("maxCombos", value)} />
        <TextField label="Parallel jobs" mono inputMode="numeric" value={draft.jobs} error={problems.jobs} onChange={(value) => on.onField("jobs", value)} />
      </Grid>
    </Stack>
  );
}

function ParamValues({ param, problems, on }: { param: ParamDraft; problems: Record<string, string>; on: OptimizeHandlers }) {
  const error = (field: ParamField) => problems[`${param.name}.${field}`];
  const set = (field: ParamField) => (value: string) => on.onParam(param.name, field, value);
  const numeric = param.type === "int" || param.type === "float";
  const inputMode = param.type === "int" ? "numeric" : param.type === "float" ? "decimal" : "text";
  const { values } = valuesOfParam(param);
  const note = param.mode !== "fixed" && values.length > 1 ? formatValuesPreview(values) : param.mode !== "fixed" && values.length === 1 ? plural(1, "value") : null;
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="end" wrap>
        {param.mode === "fixed" && param.type === "bool" ? <Select label={`Value of ${param.name}`} inline value={param.fixed} options={TRUE_FALSE} onChange={set("fixed")} /> : null}
        {param.mode === "fixed" && param.type !== "bool" ? <TextField compact label={`Value of ${param.name}`} mono inputMode={inputMode} value={param.fixed} error={error("fixed")} onChange={set("fixed")} /> : null}
        {param.mode === "list" ? <TextField compact label={`Values of ${param.name}`} mono placeholder="10, 20, 30" value={param.list} error={error("list")} onChange={set("list")} /> : null}
        {param.mode === "range" && numeric ? (
          <>
            <TextField compact label={`${param.name} from`} mono inputMode={inputMode} placeholder="from" value={param.from} error={error("from")} onChange={set("from")} />
            <Text size="sm" tone="muted">to</Text>
            <TextField compact label={`${param.name} to`} mono inputMode={inputMode} placeholder="to" value={param.to} error={error("to")} onChange={set("to")} />
            <Text size="sm" tone="muted">step</Text>
            <TextField compact label={`${param.name} step`} mono inputMode={inputMode} placeholder="step" value={param.step} error={error("step")} onChange={set("step")} />
          </>
        ) : null}
      </Stack>
      {note ? (
        <Text size="sm" tone="muted">
          {note}
        </Text>
      ) : null}
    </Stack>
  );
}

function GridEditor({ params, model, on, problems }: { params: readonly SetupParamRow[]; model: FormModel; on: OptimizeHandlers; problems: Record<string, string> }) {
  const declared = new Map(params.map((param) => [param.name, param]));
  const columns: DenseColumn<ParamDraft>[] = [
    { key: "name", header: "Name", primary: true, share: 20, cell: (param) => <Text variant="mono">{softWrap(param.name)}</Text> },
    {
      key: "declared",
      header: "Declared",
      share: 24,
      hint: "What the alpha's code declares: its type, its default and the bounds it may move in",
      cell: (param) => (
        <Text size="sm" tone="muted">
          {declaredText(declared.get(param.name))}
        </Text>
      ),
    },
    {
      key: "mode",
      header: "Search",
      share: 18,
      control: true,
      cell: (param) => (
        <Segmented
          label={`How to search ${param.name}`}
          value={param.mode}
          size="sm"
          options={MODES.filter((mode) => param.type === "int" || param.type === "float" || mode.value !== "range")}
          onChange={(mode) => on.onMode(param.name, mode as GridMode)}
        />
      ),
    },
    { key: "values", header: "Values", share: 38, control: true, cell: (param) => <ParamValues param={param} problems={problems} on={on} /> },
  ];
  if (model.draft.params.length === 0) {
    return <Text tone="muted">This alpha has no parameters to search.</Text>;
  }
  return <DenseTable label="Parameters to search" columns={columns} rows={model.draft.params} rowKey={(param) => param.name} />;
}

/** The question a grid above the cap asks: how many trials it makes, and that Run tries them all. */
export function CapDialog({ trials, onChange, onRun }: { trials: number; onChange: () => void; onRun: () => void }) {
  return (
    <Dialog
      title="This grid is above the cap"
      tone="danger"
      icon="alert"
      onClose={onChange}
      actions={
        <>
          <Button label="Change the grid" variant="secondary" onPress={onChange} />
          <Button label={`Run ${formatCount(trials)} trials`} variant="primary" onPress={onRun} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`The grid makes ${plural(trials, "trial")}, above the cap of ${formatCount(TRIAL_CAP)} that runs without asking.`}</Text>
        <Text tone="muted" size="sm">{`Run tries all ${formatCount(trials)}: the engine cannot keep only the first ${formatCount(TRIAL_CAP)}. Narrow a range, or add a constraint, to stay within the cap.`}</Text>
      </Stack>
    </Dialog>
  );
}

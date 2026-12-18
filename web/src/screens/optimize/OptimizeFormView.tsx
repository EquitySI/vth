import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { GridMode, OptimizeOptions, SplitMode } from "../../design/contract/optimize";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Columns,
  Grid,
  Notice,
  Screen,
  Segmented,
  Select,
  Skeleton,
  Stack,
  Stat,
  Text,
  TextField,
  type Option,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { formatCount, plural } from "../shared/format";
import { formatValuesPreview, humanize, softWrap } from "./format";
import {
  countText,
  dataText,
  narrowHint,
  problemsOf,
  startState,
  valuesOfParam,
  type DraftField,
  type FormModel,
  type ParamDraft,
  type ParamField,
} from "./form";

// S-11, the form of Optimize at /optimize (Spec 16 section 18.11, Spec 12 sections 2 to 4). What to
// optimize, one row per parameter (fixed, a list or a range), the constraint, the split and the limits,
// with the number of combinations counted while the person types. Start stays off until the count is in
// and nothing is wrong. PC only: the app says Open this on the PC.

export interface OptimizeFormViewProps {
  /** The alphas, profiles and objectives the form offers. */
  options: ScreenState<OptimizeOptions>;
  model: FormModel;
  /** The optimization whose settings fill the form, for the line that says so. */
  from?: string | null | undefined;
  onAlpha: (name: string) => void;
  onField: (field: DraftField, value: string) => void;
  onParam: (name: string, field: ParamField, value: string) => void;
  onMode: (name: string, mode: GridMode) => void;
  onStart: () => void;
  onRetry: () => void;
  /** Go to an address of this app. */
  onOpen: (address: string) => void;
  /** "Run on" and where the job went, above Start. */
  placement?: ReactNode;
}

const SCREEN = {
  title: "Optimize",
  subtitle: "Search the parameters of an alpha on a grid, then check the best ones on bars the search did not see",
};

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

export function OptimizeFormView(props: OptimizeFormViewProps) {
  const { options, onOpen } = props;
  if (options.status === "loading") {
    return (
      <Screen {...SCREEN}>
        <Columns
          main={
            <>
              <Card title="What to optimize">
                <Skeleton label="Loading the alphas and profiles" shape="rows" rows={3} slow={options.slow} />
              </Card>
              <Card title="Parameters">
                <Skeleton label="Loading the parameters" shape="rows" rows={4} />
              </Card>
            </>
          }
          side={
            <Card title="Start">
              <Skeleton label="Loading the start" shape="rows" rows={2} />
            </Card>
          }
        />
      </Screen>
    );
  }
  if (options.data === null) {
    return (
      <Screen {...SCREEN}>
        <ErrorNotice
          title="The choices of the form did not load"
          error={options.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={props.onRetry}
        />
      </Screen>
    );
  }
  if (options.data.alphas.length === 0) {
    return (
      <Screen {...SCREEN}>
        <EmptyState
          icon="flask"
          title="No alphas to optimize"
          action={{ label: "Write one in Alpha Studio", onPress: () => onOpen("/research/alphas") }}
        >
          <Text tone="muted">An optimization searches the parameters of an alpha, and this computer has none yet. Write one in Alpha Studio, then come back.</Text>
        </EmptyState>
      </Screen>
    );
  }
  return <Form {...props} choices={options.data} />;
}

function alphaOptions(choices: OptimizeOptions): Option[] {
  return choices.alphas.map((alpha) => ({ value: alpha.name, label: alpha.name }));
}

function objectiveOptions(choices: OptimizeOptions): Option[] {
  return choices.objectives.map((objective) => ({ value: objective.key, label: humanize(objective.key) }));
}

/** An example of a constraint made of the alpha's own parameters: "lookback < trend_span". */
function constraintExample(names: readonly string[]): string {
  const [first, second] = names;
  return first !== undefined && second !== undefined ? `${first} < ${second}` : "";
}

function Form({ choices, model, from, ...props }: OptimizeFormViewProps & { choices: OptimizeOptions }) {
  const { draft, preview } = model;
  const problems = problemsOf(draft);
  const start = startState(model);
  const refusal = preview.kind === "refused" ? preview : null;
  const alpha = choices.alphas.find((candidate) => candidate.name === draft.alpha);
  const objective = choices.objectives.find((candidate) => candidate.key === draft.objective);
  const hint = refusal?.field === "grid" ? narrowHint(draft) : null;
  return (
    <Screen {...SCREEN}>
      {from ? (
        <Notice tone="info" title={`Settings of ${from}`}>
          These are the settings of that optimization. Change what you need and start again; the old one stays as it is.
        </Notice>
      ) : null}
      {model.failure ? (
        <Notice tone="danger" title="The optimization did not start" action={{ label: "Try again", onPress: props.onStart }}>
          {`${model.failure} Nothing was started; your settings are as you left them.`}
        </Notice>
      ) : null}
      {refusal?.field === "other" ? (
        <Notice tone="danger" title="The settings could not be checked">
          {refusal.message}
        </Notice>
      ) : null}
      <Columns
        main={
          <>
            <Card title="What to optimize">
              <Grid min={160} gap={3}>
                <Select label="Alpha" value={draft.alpha} options={alphaOptions(choices)} hint={alpha?.description} onChange={props.onAlpha} />
                <Select
                  label="Profile"
                  value={draft.profile}
                  options={choices.profiles.map((value) => ({ value, label: value }))}
                  onChange={(value) => props.onField("profile", value)}
                />
                <Select
                  label="Objective"
                  value={draft.objective}
                  options={objectiveOptions(choices)}
                  hint={objective ? `${objective.description}. The search keeps the largest.` : undefined}
                  onChange={(value) => props.onField("objective", value)}
                />
              </Grid>
              {alpha ? (
                <Stack gap={2}>
                  <Text size="sm">{softWrap(dataText(alpha.data))}</Text>
                  <Grid min={140} gap={3}>
                    <TextField label="Period from" mono value={draft.start} error={problems.start} onChange={(value) => props.onField("start", value)} />
                    <TextField label="Period to" mono value={draft.end} error={problems.end} onChange={(value) => props.onField("end", value)} />
                  </Grid>
                </Stack>
              ) : null}
            </Card>

            <Card title="Parameters" actions={<Text size="sm" tone={refusal ? "danger" : "muted"} variant="number" announce>{countText(model)}</Text>}>
              <Stack gap={3}>
                {refusal?.field === "grid" ? (
                  <Notice tone="danger" title="This grid is too large">
                    {[sentence(refusal.message), hint].filter((line) => line !== null).join(" ")}
                  </Notice>
                ) : null}
                {draft.params.map((param) => (
                  <ParamCard key={param.name} param={param} problems={problems} onParam={props.onParam} onMode={props.onMode} />
                ))}
                <TextField
                  label="Constraint"
                  mono
                  value={draft.constraint}
                  placeholder={constraintExample(draft.params.map((param) => param.name))}
                  hint="Optional. Keeps only the combinations where it is true. Parameter names, numbers, + - * / //, comparisons, and, or, not and parentheses."
                  error={refusal?.field === "constraint" ? refusal.message : undefined}
                  onChange={(value) => props.onField("constraint", value)}
                />
              </Stack>
            </Card>

            <Grid min={320} gap={3}>
              <Card title="Train and test split">
                <Stack gap={3}>
                  <Segmented
                    label="How to split the bars"
                    value={draft.splitMode}
                    options={SPLITS}
                    onChange={(value) => props.onField("splitMode", value)}
                  />
                  {draft.splitMode === "fraction" ? (
                    <TextField
                      label="Share of the bars used to search"
                      mono
                      inputMode="decimal"
                      value={draft.trainShare}
                      hint="0.7 searches on the first 70 % of the bars and tests the best on the last 30 %"
                      error={problems.trainShare}
                      onChange={(value) => props.onField("trainShare", value)}
                    />
                  ) : null}
                  {draft.splitMode === "date" ? (
                    <TextField
                      label="Search on the bars before this date"
                      mono
                      placeholder="YYYY-MM-DD"
                      value={draft.splitDate}
                      hint="The bars from this date on test the best combination"
                      error={problems.splitDate}
                      onChange={(value) => props.onField("splitDate", value)}
                    />
                  ) : null}
                  {draft.splitMode === "off" ? (
                    <Notice tone="warning" title="In-sample only">
                      Without a split every number is measured on the bars the search used, so the best parameters will look better than they will trade. Keep a split to see how they do on bars the search did not see.
                    </Notice>
                  ) : null}
                </Stack>
              </Card>

              <Card title="Limits">
                <Grid min={150} gap={3}>
                  <TextField
                    label="Minimum trades"
                    mono
                    inputMode="numeric"
                    value={draft.minTrades}
                    hint="A combination with fewer trades is tried but not ranked"
                    error={problems.minTrades}
                    onChange={(value) => props.onField("minTrades", value)}
                  />
                  <TextField
                    label="Max combinations"
                    mono
                    inputMode="numeric"
                    value={draft.maxCombos}
                    hint="The most combinations one run may try"
                    error={problems.maxCombos}
                    onChange={(value) => props.onField("maxCombos", value)}
                  />
                  <TextField
                    label="Parallel jobs"
                    mono
                    inputMode="numeric"
                    value={draft.jobs}
                    hint="How many combinations run at once"
                    error={problems.jobs}
                    onChange={(value) => props.onField("jobs", value)}
                  />
                </Grid>
              </Card>
            </Grid>
          </>
        }
        side={
          <Card title="Start">
            <Stack gap={3}>
              <CombinationStat model={model} />
              {draft.splitMode === "off" ? (
                <Stack gap={1} align="start">
                  <Badge label="In-sample only" tone="warning" icon="alert" />
                  <Text size="sm" tone="muted">
                    There is no test period: every number will be measured on the bars the search used.
                  </Text>
                </Stack>
              ) : null}
              {props.placement}
              <Button
                label="Start optimization"
                icon="play"
                variant="primary"
                fill
                disabled={!start.enabled}
                busy={model.starting}
                onPress={props.onStart}
              />
              {start.reason ? (
                <Text size="sm" tone="muted" announce>
                  {start.reason}
                </Text>
              ) : props.placement ? null : (
                <Text size="sm" tone="muted">
                  It runs on this computer and opens here when it starts. You can leave this screen; it keeps running.
                </Text>
              )}
            </Stack>
          </Card>
        }
      />
    </Screen>
  );
}

function sentence(text: string): string {
  const first = `${text.charAt(0).toUpperCase()}${text.slice(1)}`;
  return /[.!?]$/.test(first) ? first : `${first}.`;
}

function CombinationStat({ model }: { model: FormModel }) {
  const { preview, draft } = model;
  if (preview.kind === "ok") {
    return (
      <Stat
        label="Combinations"
        value={formatCount(preview.combinations)}
        note={`of at most ${formatCount(Number(draft.maxCombos))}`}
        hint="Counted by the server, after the constraint"
      />
    );
  }
  if (preview.kind === "refused") {
    return <Stat label="Combinations" value="Refused" tone="danger" hint="Change the grid or the constraint, as the message says" />;
  }
  return <Stat label="Combinations" value="..." loading hint="Counting what the grid and the constraint leave" />;
}

interface ParamCardProps {
  param: ParamDraft;
  problems: Record<string, string>;
  onParam: (name: string, field: ParamField, value: string) => void;
  onMode: (name: string, mode: GridMode) => void;
}

function ParamCard({ param, problems, onParam, onMode }: ParamCardProps) {
  const error = (field: ParamField) => problems[`${param.name}.${field}`];
  const numeric = param.type === "int" || param.type === "float";
  const inputMode = param.type === "int" ? "numeric" : param.type === "float" ? "decimal" : "text";
  const { values } = valuesOfParam(param);
  const set = (field: ParamField) => (value: string) => onParam(param.name, field, value);
  return (
    <Card
      title={softWrap(param.name)}
      headingLevel={3}
      padding={3}
      tone="raised"
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          <Text size="sm" tone="muted">{`${param.type}, default ${param.defaultText}`}</Text>
          <Segmented
            label={`How to search ${param.name}`}
            value={param.mode}
            options={MODES.filter((mode) => numeric || mode.value !== "range")}
            size="sm"
            onChange={(mode) => onMode(param.name, mode as GridMode)}
          />
        </Stack>
      }
    >
      <Stack gap={2}>
        {param.mode === "fixed" ? (
          param.type === "bool" ? (
            <Select
              label="Value"
              value={param.fixed}
              options={[
                { value: "true", label: "true" },
                { value: "false", label: "false" },
              ]}
              onChange={set("fixed")}
            />
          ) : (
            <TextField label="Value" mono inputMode={inputMode} value={param.fixed} error={error("fixed")} onChange={set("fixed")} />
          )
        ) : null}
        {param.mode === "list" ? (
          <TextField
            label="Values"
            mono
            value={param.list}
            hint="Separated by commas"
            error={error("list")}
            onChange={set("list")}
          />
        ) : null}
        {param.mode === "range" ? (
          <Grid min={110} gap={3}>
            <TextField label="From" mono inputMode={inputMode} value={param.from} error={error("from")} onChange={set("from")} />
            <TextField label="To" mono inputMode={inputMode} value={param.to} error={error("to")} onChange={set("to")} />
            <TextField label="Step" mono inputMode={inputMode} value={param.step} error={error("step")} onChange={set("step")} />
          </Grid>
        ) : null}
        {values.length > 1 ? (
          <Text size="sm" tone="muted">
            {formatValuesPreview(values)}
          </Text>
        ) : values.length === 1 && param.mode !== "fixed" ? (
          <Text size="sm" tone="muted">{plural(1, "value")}</Text>
        ) : null}
      </Stack>
    </Card>
  );
}

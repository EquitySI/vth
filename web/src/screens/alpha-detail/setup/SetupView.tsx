import type { SetupAnswer, SetupLookahead } from "../../../api/alphas";
import type { ScreenState } from "../../../design/contract/common";
import { ActionBar, Badge, Button, Card, Code, Dialog, EmptyState, Notice, ProgressBar, Skeleton, Spinner, Stack, Text } from "../../../design/primitives";
import { ErrorNotice } from "../../overview/ErrorNotice";
import { formatCount, formatRatio } from "../../shared/format";
import { PlacedLine, PlacementBlock } from "../../workers/placement/PlacementBlock";
import type { PlacementHook } from "../../workers/placement/usePlacement";
import { pageAddress, runAddress } from "../pageModel";
import { DataCard, ParamsCard, TargetsCard, TimeCard } from "./SetupCards";
import { LegsCard, MatrixCard, ProfilesCard } from "./SetupMatrix";
import type { SetupOpened } from "./setupClient";
import { bestOf, cellsOf, hasGrid, hasMatrix, planText, refusedFor, runBlock, type Action, type Model, type RunMode } from "./setupModel";

// The Setup tab of one alpha: what the code declares, as sections in the order Params, Data, Targets, Time, Legs,
// Profiles, Run matrix, then the checks and the run bar. The page frame (title, tabs) is the alpha page's.

export interface SetupHandlers {
  act: (action: Action) => void;
  onRun: (mode: RunMode) => void;
  onConfirm: () => void;
  onStop: () => void;
}

export interface SetupViewProps {
  name: string;
  state: ScreenState<SetupOpened>;
  opened: SetupOpened | null;
  /** The engine's answer for the setup as it is now. */
  answer: SetupAnswer | null;
  checking: boolean;
  /** The last change could not be checked: what the engine said. */
  checkError: string | null;
  /** What the look-ahead check said of the setup and the code as they are now; null when it was not asked. */
  lookahead?: SetupLookahead | null | undefined;
  model: Model | null;
  on: SetupHandlers | null;
  onRetry: () => void;
  onOpen: (address: string) => void;
  /** "Run on": where the run of the matrix goes, and the job it became. None: it runs on this computer. */
  placement?: PlacementHook | null | undefined;
}

/** What each section needs. */
export interface SectionProps {
  opened: SetupOpened;
  answer: SetupAnswer;
  model: Model;
  on: SetupHandlers;
  onOpen: (address: string) => void;
  checkError?: string | null | undefined;
  lookahead?: SetupLookahead | null | undefined;
  placement?: PlacementHook | null | undefined;
}

const SAMPLE = `@register_alpha(
    "my_alpha",
    data={"instruments": ["BTCUSDT"], "interval": "1d"},
    lookback=60,
    ranges={"lookback": {"min": 5, "max": 120, "step": 5, "grid": [20, 60]}},
    targets=[{"venue": "binance", "kind": "spot", "symbol": "BTCUSDT"}],
)`;

export function SetupView(props: SetupViewProps) {
  const { name, state, opened, answer, model, on } = props;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Card title="Params">
          <Skeleton label="Loading the setup" shape="table" rows={4} slow={state.slow} />
        </Card>
        <Card title="Data">
          <Skeleton label="Loading the datasets" shape="rows" rows={2} />
        </Card>
      </Stack>
    );
  }
  if (!opened || !answer || !model || !on) {
    return (
      <ErrorNotice
        title="The setup did not load"
        error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
        onRetry={props.onRetry}
      />
    );
  }
  const section: SectionProps = { opened, answer, model, on, onOpen: props.onOpen, checkError: props.checkError, lookahead: props.lookahead, placement: props.placement };
  return (
    <Stack gap={3}>
      {!opened.answer.declared ? <Undeclared name={name} onOpen={props.onOpen} /> : null}
      {opened.answer.spec.summary ? <Text tone="muted">{opened.answer.spec.summary}</Text> : null}
      {props.checkError ? (
        <Notice tone="danger" title="This setup could not be checked">
          {props.checkError}
        </Notice>
      ) : null}
      <ParamsCard {...section} />
      <DataCard {...section} />
      {opened.answer.spec.targets.length > 0 ? <TargetsCard {...section} /> : null}
      <TimeCard {...section} />
      {opened.answer.spec.legs.length > 0 ? <LegsCard {...section} /> : null}
      <ProfilesCard {...section} />
      {hasMatrix(opened.answer.spec, model.draft) ? <MatrixCard {...section} /> : null}
      <ChecksCard answer={answer} checking={props.checking} lookahead={props.lookahead ?? null} />
      <RunBar {...section} />
      <CapDialog {...section} />
    </Stack>
  );
}

/** The code declares no ranges, targets or legs: the tab says what a declaration is, and still shows what was read. */
function Undeclared({ name, onOpen }: { name: string; onOpen: (address: string) => void }) {
  return (
    <EmptyState icon="file" title="This alpha declares no setup" action={{ label: "Open the code", onPress: () => onOpen(pageAddress(name, "code")), variant: "secondary" }}>
      <Stack gap={2}>
        <Text tone="muted">
          A setup is declared in the code as plain data that is read without running the alpha: the bounds of its parameters, what it trades and its legs. This tab shows what the code declares and lets you change a value only inside those bounds. Below are its parameters and data as read from the code.
        </Text>
        <Code label="Example of a declaration in the code">{SAMPLE}</Code>
      </Stack>
    </EmptyState>
  );
}

const LOOKAHEAD_BADGE = {
  passed: { label: "Passed", tone: "success", icon: "check" },
  refused: { label: "Refused", tone: "danger", icon: "alert" },
  skipped: { label: "Not tested", tone: "warning", icon: "alert" },
} as const;

function ChecksCard({ answer, checking, lookahead }: { answer: SetupAnswer; checking: boolean; lookahead: SetupLookahead | null }) {
  const { checks, plan } = answer;
  return (
    <Card title="Checks" actions={checking ? <Spinner label="Checking the setup" /> : undefined}>
      <Stack gap={2}>
        {checks.length === 0 && lookahead?.status !== "refused" ? (
          <Stack direction="row" gap={2} align="center">
            <Badge label="Passed" tone="success" icon="check" />
            <Text size="sm">Nothing is refused: every check on the setup passes.</Text>
          </Stack>
        ) : (
          checks.map((check) => (
            <Stack key={check.id} direction="row" gap={2} align="start">
              <Badge label={check.severity === "refused" ? "Refused" : "Flagged"} tone={check.severity === "refused" ? "danger" : "warning"} icon="alert" />
              <Text size="sm">{check.text}</Text>
            </Stack>
          ))
        )}
        {lookahead ? (
          <Stack direction="row" gap={2} align="start">
            <Badge {...LOOKAHEAD_BADGE[lookahead.status]} />
            <Text size="sm">{lookahead.text}</Text>
          </Stack>
        ) : null}
        <Text size="sm" tone="muted">
          {`A run is refused while a check stands above. A grid asks first above ${formatCount(plan.soft_cap)} trials and is refused above ${formatCount(plan.hard_cap)}. Every backtest checks for look-ahead before it runs.`}
        </Text>
      </Stack>
    </Card>
  );
}

function RunBar({ opened, answer, model, on, onOpen, checkError, lookahead, placement }: SectionProps) {
  const { run, draft } = model;
  const { spec } = opened.answer;
  const grid = hasGrid(spec, draft);
  const mode: RunMode = grid ? "grid" : "one";
  const placed = placement?.view.blocked ?? null;
  const blockOne = runBlock(refusedFor(answer, "one", lookahead), Boolean(checkError)) ?? placed;
  const blockGrid = runBlock(refusedFor(answer, "grid", lookahead), Boolean(checkError)) ?? placed;
  const looking = run.phase === "checking";
  const busy = looking || run.phase === "starting" || run.phase === "running";
  const cells = cellsOf(spec, draft);
  // One cell draws no matrix: how it went is said here.
  const single = cells.length === 1 ? run.cells[cells[0]?.key ?? ""] : undefined;
  const moved = Object.values(run.cells).some((cell) => cell.status !== "queued");
  const block = mode === "grid" ? blockGrid : blockOne;
  return (
    <ActionBar label="Run">
      <Stack gap={1}>
        {placement ? <PlacementBlock model={placement.model} view={placement.view} on={placement.on} inline /> : null}
        <Stack direction="row" gap={3} align="center" wrap>
          <Button label="Run" icon="play" variant={grid ? "secondary" : "primary"} disabled={blockOne !== null || busy} busy={busy && run.mode === "one"} onPress={() => on.onRun("one")} />
          <Button label="Run grid" icon="play" variant={grid ? "primary" : "secondary"} disabled={!grid || blockGrid !== null || busy} busy={busy && run.mode === "grid"} onPress={() => on.onRun("grid")} />
          {busy ? <Button label="Stop" icon="stop" variant="ghost" onPress={on.onStop} /> : null}
          {looking ? <Spinner size="sm" /> : null}
          <Text size="sm" variant="number" tone={block && !looking ? "danger" : "muted"} announce>
            {looking ? "Checking for look-ahead" : (block ?? planText(answer.plans[mode]))}
          </Text>
        </Stack>
        {!grid ? <Text size="sm" tone="muted">Run grid is off: no parameter has Grid ticked. Tick Grid on a parameter to search a range of values.</Text> : null}
        {placement && run.phase !== "idle" && !looking ? <PlacedLine model={placement.model} on={placement.on} ended={!busy} /> : null}
        {single?.status === "running" ? <ProgressBar label="Trials done" value={single.total === 0 ? 0 : single.done / single.total} /> : null}
        {single?.status === "done" ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <Text size="sm" announce>{`${bestOf(single.trials)}: Sharpe ratio ${formatRatio(single.sharpe)} at ${single.best}`}</Text>
            {single.run_id ? <Button label={`Open run ${single.run_id}`} variant="link" size="sm" onPress={() => onOpen(runAddress(single.run_id ?? ""))} /> : null}
          </Stack>
        ) : null}
        {single?.status === "refused" ? <Text size="sm" tone="danger" announce>{`The run was refused: ${single.reason}`}</Text> : null}
        {run.phase === "done" ? <Text size="sm" announce>{`The run is done: ${formatCount(run.runs.length)} ${run.runs.length === 1 ? "backtest" : "backtests"} stored.`}</Text> : null}
        {run.phase === "failed" && run.failure ? <Text size="sm" tone="danger" announce>{moved ? `The run did not finish. ${run.failure}` : `The run did not start. ${run.failure}`}</Text> : null}
        <Text size="sm" tone="muted">Every run stores the resolved setup, the code version and the data snapshot.</Text>
      </Stack>
    </ActionBar>
  );
}

function CapDialog({ answer, model, on, placement }: SectionProps) {
  if (!model.confirm) {
    return null;
  }
  const { trials } = model.confirm;
  const close = () => on.act({ type: "cancelAsk" });
  return (
    <Dialog
      title={`Run ${formatCount(trials)} trials?`}
      icon="alert"
      onClose={close}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={close} />
          <Button label={`Run ${formatCount(trials)} trials`} variant="primary" onPress={on.onConfirm} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`This grid is ${formatCount(trials)} trials, above the cap of ${formatCount(answer.plan.soft_cap)} that runs without asking.`}</Text>
        <Text tone="muted" variant="number">
          {planText(answer.plans.grid)}
        </Text>
        <Text tone="muted">{`It runs on ${placement?.view.where ?? "this computer"}. Stop ends it after the trial that is running.`}</Text>
      </Stack>
    </Dialog>
  );
}

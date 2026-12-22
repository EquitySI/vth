import { EXAMPLE_STEPS, type ExamplesCreated, type ExamplesView } from "../../design/contract/overview";
import { Badge, Button, Card, Dialog, Icon, KeyValue, Notice, ProgressBar, Stack, Steps, Text, type StepItem } from "../../design/primitives";
import { plural } from "../shared/format";
import { ErrorNotice } from "../overview/ErrorNotice";
import { WHAT_IT_CREATES } from "./examples";
import { progressOf, stepRows } from "./steps";

// Generate examples (S-35) drawn over the Overview: the confirmation dialog, then a progress card while it
// runs, then a notice or a partial result on the Overview (Spec 16 section 18.32).

export interface ExamplesActions {
  /** Opens the confirmation. */
  onAsk: () => void;
  onCancel: () => void;
  /** Generate, in the confirmation. A promise it returns keeps the button busy until the command has begun. */
  onConfirm: () => unknown;
  /** Run the failed steps again. */
  onRunFailed: () => unknown;
  onDismiss: () => void;
  /** Ask the server again how the examples are. */
  onRetry: () => void;
  /** Open the guide, where the app has a way to show it: without one the button is left out and the text names the file. */
  onOpenGuide?: (() => void) | undefined;
  /** Show the jobs list with the job. */
  onShowJobs: () => void;
  onOpen: (address: string) => void;
}

function itemsOf(view: ExamplesView): StepItem[] {
  return stepRows(view.steps).map((row) => ({
    id: String(row.index),
    label: row.label,
    state: row.state,
    error: row.error ? `${row.error.code}: ${row.error.message}` : undefined,
  }));
}

function createdLine(created: ExamplesCreated | null): string {
  if (!created) {
    return "";
  }
  return [
    plural(created.alphas.length, "alpha"),
    plural(created.datasets.length, "dataset"),
    plural(created.runs.length, "run"),
    plural(created.optimizations.length, "optimization"),
    plural(created.departments.length, "department"),
    plural(created.bots.length, "agent"),
  ].join(", ");
}

/** Where the guide is: `examples generate` writes it in the home folder. */
export function guideLine(view: ExamplesView): string {
  return `The guide ${view.status?.guide ?? "EXAMPLES.md"} is in your home folder.`;
}

function RunningCard({ view, actions }: { view: ExamplesView; actions: ExamplesActions }) {
  const progress = progressOf(view.steps);
  const now = progress.current;
  return (
    <Card title="Generating examples" tone="info" actions={<Badge label="Running" tone="info" dot />}>
      <Stack gap={3}>
        <Stack gap={2}>
          <Text weight="medium" announce>
            {now ? `Step ${now.index} of ${progress.total}: ${now.label}` : `${progress.done} of ${progress.total} steps done`}
          </Text>
          <ProgressBar label="Generate examples progress" value={progress.share} />
        </Stack>
        <Steps label="Example steps" steps={itemsOf(view)} dense />
        <Stack direction="row" gap={2} align="center" wrap>
          <Icon name="shield" size={16} />
          <Text size="sm" tone="muted">
            It runs as a job and takes a few minutes. You can keep working; Generate is off until it ends.
          </Text>
          <Button size="sm" variant="secondary" icon="terminal" label="Show jobs" onPress={actions.onShowJobs} />
        </Stack>
      </Stack>
    </Card>
  );
}

function PartialCard({ view, actions }: { view: ExamplesView; actions: ExamplesActions }) {
  const status = view.status;
  const done = status?.done ?? 0;
  const failed = status?.failed ?? 0;
  // Every step of the run counts, the skipped ones too (a step whose input failed is skipped).
  const total = view.steps.length > 0 ? view.steps.length : done + failed;
  return (
    <Card title={`${done} of ${total} steps done`} tone="warning" actions={<Badge label="Needs a second run" tone="warning" icon="alert" />}>
      <Stack gap={3}>
        <Text>
          {`${plural(failed, "step")} failed. The steps that do not need it ran, so most of the examples exist: ${createdLine(view.created)}.`}
        </Text>
        <Steps label="Example steps" steps={itemsOf(view)} dense />
        <Stack direction="row" gap={2} wrap>
          <Button label="Run the failed steps again" icon="refresh" onPress={actions.onRunFailed} />
          {actions.onOpenGuide ? <Button label="Open the guide" variant="secondary" icon="book" onPress={actions.onOpenGuide} /> : null}
        </Stack>
        <Text size="sm" tone="muted">{guideLine(view)}</Text>
      </Stack>
    </Card>
  );
}

function DoneCard({ view, actions }: { view: ExamplesView; actions: ExamplesActions }) {
  return (
    <Card
      title="Examples ready"
      tone="success"
      actions={<Button label="Dismiss" iconOnly icon="close" variant="ghost" size="sm" onPress={actions.onDismiss} />}
    >
      <Stack gap={3}>
        <Text>{`All ${view.status?.done ?? EXAMPLE_STEPS.length} steps are done: ${createdLine(view.created)}. Nothing left this PC.`}</Text>
        <Stack direction="row" gap={2} wrap>
          {actions.onOpenGuide ? <Button label="Open the guide" icon="book" onPress={actions.onOpenGuide} /> : null}
          <Button label="Open the runs" variant="secondary" icon="runs" onPress={() => actions.onOpen("/research/runs")} />
          <Button label="Open the agents" variant="secondary" icon="bot" onPress={() => actions.onOpen("/agents")} />
        </Stack>
        <Text size="sm" tone="muted">{guideLine(view)}</Text>
      </Stack>
    </Card>
  );
}

/** What the phase puts on the Overview, above its cards. Offer and confirm put nothing: the offer is the
 * Overview's empty state, and the question is the dialog. */
export function ExamplesStatus({ examples, actions }: { examples: ExamplesView; actions: ExamplesActions }) {
  switch (examples.phase) {
    case "running":
      return <RunningCard view={examples} actions={actions} />;
    case "partial":
      return <PartialCard view={examples} actions={actions} />;
    case "done":
      return <DoneCard view={examples} actions={actions} />;
    case "error":
      return examples.error?.code === "EXAMPLES_BUSY" ? (
        <Notice
          tone="warning"
          title="Examples are being generated already"
          action={{ label: "Show the job", onPress: actions.onShowJobs }}
          secondaryAction={{ label: "Check again", onPress: actions.onRetry }}
        >
          {`${examples.job?.label ?? "examples generate"} is running as a job. Wait for it to end, then the Overview fills in.`}
        </Notice>
      ) : examples.error ? (
        <ErrorNotice title="Examples could not start" error={examples.error} onRetry={actions.onRetry} />
      ) : null;
    default:
      return null;
  }
}

/** The question before anything is made: what it creates, that nothing leaves the PC, and how long it takes. */
export function ExamplesConfirm({ actions }: { actions: ExamplesActions }) {
  return (
    <Dialog
      title="Generate examples"
      icon="sparkles"
      onClose={actions.onCancel}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={actions.onCancel} />
          <Button label="Generate" icon="sparkles" onPress={actions.onConfirm} />
        </>
      }
    >
      <Text>This creates a small set of examples, so you have something to work with:</Text>
      <KeyValue columns={1} items={WHAT_IT_CREATES.map((item) => ({ label: item.label, value: item.value }))} />
      <Stack direction="row" gap={2} align="start">
        <Icon name="shield" size={16} />
        <Text size="sm" tone="muted">
          Nothing leaves this PC; it takes a few minutes. It runs as a job, so you can follow it under Jobs in the top bar.
        </Text>
      </Stack>
    </Dialog>
  );
}

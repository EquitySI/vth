import type { ErrorView } from "../../design/contract/common";
import type { ExampleFund, ExampleStatus } from "../../design/contract/settings";
import { Button, Card, Columns, Dialog, KeyValue, Notice, Skeleton, Stack, StatusChip, Text } from "../../design/primitives";
import { fundLines, offers, phaseChip, undoPlan, writeBlocked } from "../generate-examples/fund";
import { ExampleCounts, ExampleItemList, ExamplesProgress, ExampleStepList } from "../generate-examples/FundParts";
import { useExampleFund, type ExampleFundActions, type ExampleFundOptions, type FundData, type FundUi } from "../generate-examples/useExampleFund";
import { ErrorNotice } from "./ErrorNotice";

// The Settings Examples tab (Spec 18 sections 8.6 to 8.9): one click sets up the full example fund, a job of 15 steps
// that survives a reload; each item shows its state in words; Undo removes only what the setup made. It reads when it is
// opened, not with the rest of Settings. The server refuses every examples command to a remote, which is told so.

interface PartProps {
  data: FundData;
  ui: FundUi;
  actions: ExampleFundActions;
}

function Refusal({ error, status, actions }: { error: ErrorView; status: ExampleStatus; actions: ExampleFundActions }) {
  const busy = error.code === "EXAMPLES_BUSY";
  const stopped = error.code === "CANCELLED";
  const what = status.job?.kind === "undo" ? "The undo" : "The setup";
  return (
    <Notice
      tone="warning"
      title={busy ? "Another setup runs" : stopped ? `${what} was stopped` : `${what} did not finish`}
      secondaryAction={{ label: "Dismiss", onPress: actions.onDismiss }}
    >
      {`${error.code}: ${error.message}`}
    </Notice>
  );
}

function HeaderCard({ data: { status }, ui, actions }: PartProps) {
  const chip = phaseChip(status);
  const offer = offers(status);
  const blocked = writeBlocked(status);
  const job = status.busy ? undefined : status.job?.id;
  return (
    <Card title="Example fund" actions={<StatusChip label={chip.label} tone={chip.tone} />}>
      <Stack gap={3}>
        <Text>A full team to look around in, with research to open. Nothing in it trades: no live account, no paper session, no order.</Text>
        <Stack direction="row" gap={2} align="center" wrap>
          {offer.setup ? (
            <Button
              label={offer.setup === "first" ? "Set up full example" : "Set up again"}
              icon={offer.setup === "first" ? "sparkles" : "refresh"}
              popup="dialog"
              disabled={blocked !== null}
              onPress={() => actions.onAsk("setup")}
            />
          ) : null}
          {offer.undo ? <Button label="Undo" icon="trash" variant="secondary" popup="dialog" disabled={blocked !== null} onPress={() => actions.onAsk("undo")} /> : null}
          {job ? <Button label={`Show the job ${job}`} variant="link" onPress={() => actions.onOpen(`/jobs/${encodeURIComponent(job)}`)} /> : null}
        </Stack>
        {blocked !== null || offer.setup === "again" ? (
          <Text size="sm" tone="muted">
            {blocked ?? "Set up again adds only what is missing. Nothing that exists changes."}
          </Text>
        ) : null}
        {ui.refused ? <Refusal error={ui.refused} status={status} actions={actions} /> : null}
      </Stack>
    </Card>
  );
}

function SetupDialog({ fund, actions }: { fund: ExampleFund; actions: ExampleFundActions }) {
  return (
    <Dialog
      title="Set up the full example?"
      icon="sparkles"
      size="medium"
      onClose={actions.onCloseDialog}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={actions.onCloseDialog} />
          <Button label="Set up full example" icon="sparkles" onPress={actions.onSetup} />
        </>
      }
    >
      <Stack gap={3}>
        <KeyValue columns={1} items={fundLines(fund)} />
        <Text size="sm" tone="muted">
          It writes files on this PC and never places an order. An account whose secret is not set is skipped, and secrets stay masked.
        </Text>
      </Stack>
    </Dialog>
  );
}

function UndoDialog({ status, actions }: { status: ExampleStatus; actions: ExampleFundActions }) {
  return (
    <Dialog
      title="Remove the example fund?"
      tone="danger"
      icon="trash"
      onClose={actions.onCloseDialog}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={actions.onCloseDialog} />
          <Button label="Undo the example" variant="danger" onPress={actions.onUndo} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>Removes only what the setup made and you did not change:</Text>
        <ExampleCounts items={undoPlan(status.items)} />
        <Text>Your own agents, schedules and accounts stay.</Text>
        <Text size="sm" tone="muted">
          The simulated bars stay in the shared data store, because another dataset may read them.
        </Text>
      </Stack>
    </Dialog>
  );
}

function Loaded({ data, ui, actions }: PartProps) {
  const { status, fund } = data;
  return (
    <>
      <Columns
        ratio="1:1"
        main={
          <Stack gap={3}>
            <HeaderCard data={data} ui={ui} actions={actions} />
            {status.job && !status.busy ? (
              <Card title={status.job.kind === "undo" ? "Undo of the example" : "Setup of the example"} headingLevel={3}>
                <Stack gap={3}>
                  <ExamplesProgress status={status} continuing={ui.following} />
                  <ExampleStepList status={status} />
                </Stack>
              </Card>
            ) : null}
          </Stack>
        }
        side={
          <Card title="What the example holds" headingLevel={3}>
            <ExampleItemList status={status} fund={fund} copied={ui.copied} onCopy={actions.onCopy} onOpen={actions.onOpen} />
          </Card>
        }
      />
      {ui.dialog === "setup" ? <SetupDialog fund={fund} actions={actions} /> : null}
      {ui.dialog === "undo" ? <UndoDialog status={status} actions={actions} /> : null}
    </>
  );
}

/** What a page of the example shows when nothing could be read: a remote is told where the example is run. */
export function ExampleUnread({ error, onRetry }: { error: ErrorView | null; onRetry: () => void }) {
  if (error?.code === "MAIN_CONSOLE_ONLY") {
    return (
      <Notice icon="lock" title="Only at the main's own console">
        The example writes files on the main, so it is set up, read and removed only there. Open this page on the main.
      </Notice>
    );
  }
  return (
    <ErrorNotice
      title="The example fund could not be read"
      error={error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: "examples status" }}
      onRetry={onRetry}
    />
  );
}

export function ExamplesTab(props: ExampleFundOptions) {
  const { state, ui, actions } = useExampleFund(props);
  if (state.status === "loading") {
    return <Skeleton label="Loading the example fund" slow={state.slow} shape="detail" rows={5} />;
  }
  if (!state.data) {
    return <ExampleUnread error={state.error} onRetry={actions.onRetry} />;
  }
  return (
    <Stack gap={3}>
      {state.stale && state.error ? <ErrorNotice tone="warning" title="The example fund could not be read again" error={state.error} onRetry={actions.onRetry} /> : null}
      <Loaded data={state.data} ui={ui} actions={actions} />
    </Stack>
  );
}

import { useEffect, useEffectEvent, useRef } from "react";
import type { ExamplesApi, ExamplesView } from "../../design/contract/overview";
import { Button, Card, Icon, KeyValue, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { formatDateTime } from "../shared/format";
import { ExamplesConfirm, ExamplesStatus, guideLine, type ExamplesActions } from "./ExamplesLayer";
import { WHAT_IT_CREATES, canGenerate } from "./examples";
import { useExamples } from "./useExamples";
import type { ExamplesFlowStore } from "./flow";

// S-35: Generate examples on its own screen (Spec 16 section 18.32): the question that lists what it makes, the progress
// of each step, then the result. It opens with the question asked when nothing was generated yet; the run is a job, so
// the person can leave and come back to the steps so far.

export interface GenerateExamplesProps {
  api: ExamplesApi;
  now: () => string;
  onOpen: (address: string) => void;
  /** Show the jobs list. */
  onShowJobs: () => void;
  /** Open the guide, where the app can show a file. */
  onOpenGuide?: (() => void) | undefined;
  /** Where the run is kept; the window's own unless a test gives one. */
  flow?: ExamplesFlowStore | undefined;
}

export function GenerateExamples({ api, now, onOpen, onShowJobs, onOpenGuide, flow }: GenerateExamplesProps) {
  const examples = useExamples(api, { now, onGenerated: () => undefined, ...(flow ? { flow } : {}) });
  const view = examples.state.data;
  const actions: ExamplesActions = { ...examples.actions, onOpenGuide, onShowJobs, onOpen };

  // Opened with nothing generated: the question is asked at once, once.
  const asked = useRef(false);
  const ask = useEffectEvent(() => examples.ask());
  const ready = view !== null && view.phase === "offer" && view.status?.generated === false;
  useEffect(() => {
    if (ready && !asked.current) {
      asked.current = true;
      ask();
    }
  }, [ready]);

  let body;
  if (view === null) {
    body =
      examples.state.status === "error" && examples.state.error ? (
        <ErrorNotice title="Examples did not load" error={examples.state.error} onRetry={actions.onRetry} />
      ) : (
        <Card title="Generate examples">
          <Skeleton label="Loading examples" shape="rows" rows={4} slow={examples.state.slow} />
        </Card>
      );
  } else {
    body = (
      <>
        <ExamplesStatus examples={view} actions={actions} />
        <Offer view={view} actions={actions} />
      </>
    );
  }

  return (
    <Screen title="Generate examples" subtitle="Demo alphas, simulated data, runs and agents, made on this PC">
      {body}
      {view?.phase === "confirm" ? <ExamplesConfirm actions={actions} /> : null}
    </Screen>
  );
}

/** The card the screen rests on while nothing runs: what Generate makes, or that it was made. */
function Offer({ view, actions }: { view: ExamplesView; actions: ExamplesActions }) {
  if (view.phase !== "offer" && view.phase !== "confirm") {
    return null;
  }
  if (view.status?.generated) {
    return (
      <Card title="Examples ready" tone="success">
        <Stack gap={3}>
          <Text>{`The examples were generated${view.status.at ? ` on ${formatDateTime(view.status.at)} UTC` : ""}: ${view.status.done} steps done${view.status.failed > 0 ? `, ${view.status.failed} failed` : ""}.`}</Text>
          <Stack direction="row" gap={2} wrap>
            <Button label="Open the runs" icon="runs" onPress={() => actions.onOpen("/research/runs")} />
            <Button label="Open the agents" variant="secondary" icon="bot" onPress={() => actions.onOpen("/agents")} />
            {actions.onOpenGuide ? <Button label="Open the guide" variant="secondary" icon="book" onPress={actions.onOpenGuide} /> : null}
          </Stack>
          <Text size="sm" tone="muted">{guideLine(view)}</Text>
        </Stack>
      </Card>
    );
  }
  return (
    <Card title="What Generate examples makes">
      <Stack gap={3}>
        <KeyValue columns={1} items={WHAT_IT_CREATES.map((item) => ({ label: item.label, value: item.value }))} />
        <Stack direction="row" gap={2} align="start">
          <Icon name="shield" size={16} />
          <Text size="sm" tone="muted">Nothing leaves this PC; it takes a few minutes. It runs as a job, so you can follow it under Jobs in the top bar.</Text>
        </Stack>
        <Stack direction="row" gap={2} wrap>
          <Button label="Generate examples" icon="sparkles" popup="dialog" disabled={!canGenerate(view)} onPress={actions.onAsk} />
        </Stack>
      </Stack>
    </Card>
  );
}

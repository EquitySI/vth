import type { ReactNode } from "react";
import type { ViewedFrom } from "../../design/contract/workers";
import { Badge, Button, Card, CodeView, CopyCode, Grid, KeyValue, Notice, Screen, Stack, Stepper, Text, TextField } from "../../design/primitives";
import { AllowList, Fingerprint, WorkerStateChip } from "./parts";
import {
  WORKER_MAY,
  WORKER_NEVER,
  addressOf,
  canCheck,
  codeProblem,
  exampleConsole,
  failureWords,
  fingerprintProblem,
  groupedFingerprint,
  stepStates,
  urlProblem,
  type AddModel,
} from "./addWorker";
import { ONLY_AT_MAIN, ONLY_AT_MAIN_WHY, WORKER_IS } from "./workers";

// Add worker (UX-10, PC): a page, not a dialog, with the four steps on one line at its top. Each refusal says what
// happened and which side must act; a fingerprint that differs stops the flow. A pure view of the flow's model.

export interface AddWorkerViewProps {
  model: AddModel;
  viewed: ViewedFrom;
  mainName: string;
  /** The text copied just now: its Copy button says Copied. */
  copied: string | null;
  /** The gallery draws a press on its way. */
  busy?: "add" | undefined;
  onCopy: (text: string) => void;
  onNext: () => void;
  onBack: () => void;
  onUrl: (text: string) => void;
  onCode: (text: string) => void;
  onFingerprint: (text: string) => void;
  /** Next on step 2: checks the fields. */
  onCheck: () => void;
  /** Add returns the promise that keeps its button busy. */
  onMatch: () => void;
  onDiffer: () => void;
  onAdd: () => unknown;
  onRestart: () => void;
  onOpenWorker: (id: string) => void;
  onWorkers: () => void;
}

const PAIR_COMMAND = "vth nodes pair-code";
const EXAMPLE_LISTEN = "100.101.102.140:8765";
const EXAMPLE_FP = "4f3a91c07b2ed4189a65f03cb147e28d0c1d2e3f405162738495a6b7c8d9eaf0";

export function AddWorkerView(props: AddWorkerViewProps) {
  const { model } = props;
  const back = { label: "Workers", onPress: props.onWorkers };
  if (props.viewed.from === "remote") {
    return (
      <Screen title="Add worker" subtitle="Seen from a remote" back={back}>
        <Notice tone="info" icon="lock" title={ONLY_AT_MAIN} action={{ label: "Back to Workers", onPress: props.onWorkers }}>
          {`${ONLY_AT_MAIN_WHY} Open the main's web UI on ${props.mainName} itself to add a worker.`}
        </Notice>
      </Screen>
    );
  }
  return (
    <Screen title="Add worker" subtitle={`Pair another computer as a worker of ${props.mainName}. Codes last 15 minutes and work once.`} back={back}>
      <Stack gap={3}>
        <Stepper label="Steps of adding a worker" steps={stepStates(model)} />
        {model.step === "worker" ? <OnWorker {...props} /> : null}
        {model.step === "main" ? <OnMain {...props} /> : null}
        {model.step === "compare" ? <Compare {...props} /> : null}
        {model.step === "scope" ? <Scope {...props} /> : null}
        {model.step === "done" ? <Done {...props} /> : null}
      </Stack>
    </Screen>
  );
}

function Step({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <Card title={title}>
      <Stack gap={3}>
        {children}
        {actions ? (
          <Stack direction="row" gap={2} wrap>
            {actions}
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}

function OnWorker(props: AddWorkerViewProps) {
  const example = exampleConsole("ABCD-EFGH", EXAMPLE_FP, EXAMPLE_LISTEN);
  return (
    <Step title="1. On the worker" actions={<Button label="Next: on this main" icon="arrowRight" onPress={props.onNext} />}>
      <Text>{WORKER_IS}</Text>
      <Text>On the computer that will be the worker, open a terminal and run:</Text>
      <CopyCode label="Pairing command" value={PAIR_COMMAND} copied={props.copied === PAIR_COMMAND} onCopy={() => props.onCopy(PAIR_COMMAND)} />
      <Stack gap={1}>
        <Stack direction="row" gap={2} align="center">
          <Text weight="medium">It prints its address, its fingerprint and a code:</Text>
          <Badge label="Example output" tone="warning" icon="info" quiet />
        </Stack>
        <CodeView label="Example output of vth nodes pair-code" code={example} plain />
      </Stack>
      <Text tone="muted" size="sm">
        If the worker is not serving yet, start it there with vth serve --node. It listens on the LAN or the VPN only, never on a public address unless asked.
      </Text>
    </Step>
  );
}

function FailureNotice({ props }: { props: AddWorkerViewProps }) {
  const failure = props.model.failure;
  if (!failure) {
    return null;
  }
  const words = failureWords(failure, props.model.url, props.mainName);
  const restart = words.stop ? { label: "Start again", onPress: props.onRestart } : undefined;
  return (
    <Notice tone={failure.kind === "CODE_WRONG" || failure.kind === "RATE_LIMITED" || failure.kind === "CODE_EXPIRED" ? "warning" : "danger"} title={words.title} action={restart}>
      <Stack gap={1}>
        <Text>{words.body}</Text>
        {words.lines.map((line) => (
          <Text key={line} variant="mono" size="sm">
            {`Tried: ${line}`}
          </Text>
        ))}
      </Stack>
    </Notice>
  );
}

function OnMain(props: AddWorkerViewProps) {
  const { model } = props;
  const urlError = model.tried ? urlProblem(model.url) : null;
  const codeError = model.tried ? codeProblem(model.code) : null;
  const fingerprintError = model.tried ? fingerprintProblem(model.fingerprint) : null;
  const limited = model.failure?.kind === "RATE_LIMITED";
  return (
    <Step
      title="2. On this main"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button label="Next: compare" icon="arrowRight" disabled={limited} onPress={props.onCheck} />
        </>
      }
    >
      {model.differs ? (
        <Notice tone="danger" icon="halt" title="Type the fingerprint again">
          The fingerprint typed here was not the one on the worker's console. Read it again there, group by group. Nothing was sent.
        </Notice>
      ) : null}
      <Text>Type the address, the code and the fingerprint the worker printed. Nothing is sent until Add worker.</Text>
      <Grid min={260} gap={3}>
        <TextField
          label="Worker address"
          value={model.url}
          onChange={props.onUrl}
          mono
          placeholder={`https://${EXAMPLE_LISTEN}`}
          hint="https://HOST:PORT, as Address shows it"
          inputMode="url"
          autoComplete="off"
          error={urlError ?? undefined}
        />
        <TextField
          label="Pairing code"
          value={model.code}
          onChange={props.onCode}
          mono
          large
          hint="8 characters, shown ABCD-EFGH on the worker's console. Single use."
          autoComplete="one-time-code"
          maxLength={9}
          error={codeError ?? undefined}
        />
      </Grid>
      <TextField
        label="Fingerprint"
        value={model.fingerprint}
        onChange={props.onFingerprint}
        mono
        hint="64 hex digits, as Fingerprint shows it; colons may stay"
        autoComplete="off"
        maxLength={95}
        error={fingerprintError ?? undefined}
      />
      {!canCheck(model) && !model.tried && !limited ? (
        <Text tone="muted" size="sm">
          Next needs all three: an address, the 8-character code and the fingerprint.
        </Text>
      ) : null}
      <FailureNotice props={props} />
    </Step>
  );
}

function Compare(props: AddWorkerViewProps) {
  const { model } = props;
  return (
    <Step
      title="3. Compare the fingerprint"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button variant="danger" label="They differ" icon="close" onPress={props.onDiffer} />
          <Button label="They match" icon="check" onPress={props.onMatch} />
        </>
      }
    >
      <Text>
        Compare the fingerprint typed here, row by row, with the one on the worker's console. Go on only if every group is the same: the main trusts
        only a worker that answers with this fingerprint.
      </Text>
      <Fingerprint label="Fingerprint typed here" value={groupedFingerprint(model.fingerprint)} />
      <KeyValue
        columns="line"
        items={[
          { label: "Address", value: addressOf(model.url), mono: true },
          { label: "Code", value: model.code, mono: true },
        ]}
      />
    </Step>
  );
}

function Scope(props: AddWorkerViewProps) {
  const { model } = props;
  return (
    <Step
      title="4. Scope"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button label="Add worker" icon="plus" busy={props.busy === "add"} disabled={model.failure?.kind === "FINGERPRINT_DIFFERS"} onPress={props.onAdd} />
        </>
      }
    >
      <Stack direction="row" gap={2} align="center" wrap>
        <Text>Scope</Text>
        <Badge label="worker" tone="info" icon="server" />
        <Text tone="muted" size="sm">
          The same for every worker; it cannot be widened.
        </Text>
      </Stack>
      <Grid min={260} gap={3}>
        <AllowList label="The worker may" items={WORKER_MAY} />
        <AllowList label="Never" items={WORKER_NEVER} refused />
      </Grid>
      <Text tone="muted" size="sm">
        The worker is named by its host name. Add worker dials it, checks its fingerprint, pairs with the code and keeps its token on this main.
      </Text>
      <FailureNotice props={props} />
    </Step>
  );
}

function Done(props: AddWorkerViewProps) {
  const added = props.model.added;
  if (!added) {
    return null;
  }
  return (
    <Card tone="success">
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text weight="bold">{`${added.name} added`}</Text>
          <WorkerStateChip state={added.state} />
        </Stack>
        <Text>{`The main stored its token and pinned its fingerprint. Open it to see what ${added.name} has ready (datasets and plugins).`}</Text>
        <Stack direction="row" gap={2} wrap>
          <Button label={`Open ${added.name}`} icon="arrowRight" onPress={() => props.onOpenWorker(added.id)} />
          <Button variant="secondary" label="Back to Workers" onPress={props.onWorkers} />
          <Button variant="ghost" label="Add another" icon="plus" onPress={props.onRestart} />
        </Stack>
      </Stack>
    </Card>
  );
}

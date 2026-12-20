import type { ReactNode } from "react";
import type { ViewedFrom } from "../../design/contract/workers";
import { Badge, Button, Card, CodeView, CopyCode, Grid, KeyValue, Notice, Screen, Stack, Stepper, Text, TextField } from "../../design/primitives";
import { formatCountdown } from "../shared/format";
import { AllowList, Fingerprint, WorkerStateChip } from "./parts";
import {
  NAME_MAX,
  WORKER_MAY,
  WORKER_NEVER,
  addNameProblem,
  canCheck,
  codeProblem,
  exampleConsole,
  failureWords,
  fingerprintProblem,
  limited,
  stepStates,
  urlProblem,
  type AddModel,
} from "./addWorker";
import { ONLY_AT_MAIN, ONLY_AT_MAIN_WHY, WORKER_IS } from "./workers";

// Add worker (UX-10, PC): a page, not a dialog, with the four steps on one line at its top. Each refusal says what
// happened and which side must act, with the tries left or the seconds to wait; a fingerprint that differs stops the
// flow. A pure view of the flow's model.

export interface AddWorkerViewProps {
  model: AddModel;
  viewed: ViewedFrom;
  mainName: string;
  /** The text copied just now: its Copy button says Copied. */
  copied: string | null;
  /** The gallery draws a press on its way. */
  busy?: "check" | "add" | undefined;
  /** Seconds left on the code, counted from the worker's answer to Check. */
  codeLeft: number | null;
  /** Seconds left on a rate limit, counted from the refusal. */
  lockLeft: number | null;
  onCopy: (text: string) => void;
  onNext: () => void;
  onBack: () => void;
  onUrl: (text: string) => void;
  onCode: (text: string) => void;
  onFingerprint: (text: string) => void;
  onName: (text: string) => void;
  /** Check and Add return the promise that keeps their button busy. */
  onCheck: () => unknown;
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
  const waiting = failure.kind === "RATE_LIMITED" && props.lockLeft !== null;
  const title = waiting ? (props.lockLeft === 0 ? "You may check a code again" : `Too many wrong codes: wait ${formatCountdown(props.lockLeft ?? 0)}`) : words.title;
  const warn = ["CODE_WRONG", "CODE_USED", "RATE_LIMITED", "CODE_EXPIRED", "NAME_TAKEN"].includes(failure.kind);
  const next = words.next;
  return (
    <Notice tone={warn ? "warning" : "danger"} title={title} action={restart}>
      <Stack gap={1}>
        <Text>{waiting ? "The worker stops taking codes for a while after wrong ones, so a code cannot be guessed. Check is off until the wait ends." : words.body}</Text>
        {next ? (
          <Stack gap={1}>
            <Text weight="medium">{`Next: ${next.where}`}</Text>
            <CopyCode label="Next step command" value={next.command} copied={props.copied === next.command} onCopy={() => props.onCopy(next.command)} />
          </Stack>
        ) : null}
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
  const locked = limited(model, props.lockLeft);
  return (
    <Step
      title="2. On this main"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button label="Check" icon="shield" kind="read" needsMain busy={props.busy === "check"} disabled={locked} onPress={props.onCheck} />
        </>
      }
    >
      <Text>
        Type the address, the code and the fingerprint the worker printed. Check dials only that address, trusts only a certificate with that fingerprint and
        reads who answers. Nothing is stored yet.
      </Text>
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
      {!canCheck(model, props.lockLeft) && !model.tried && !locked ? (
        <Text tone="muted" size="sm">
          Check needs all three: an address, the 8-character code and the fingerprint.
        </Text>
      ) : null}
      <FailureNotice props={props} />
    </Step>
  );
}

function codeWords(left: number | null): string {
  if (left === null) {
    return "valid";
  }
  return left > 0 ? `valid for ${formatCountdown(left)}` : "expired";
}

function Compare(props: AddWorkerViewProps) {
  const probe = props.model.probe;
  if (!probe) {
    return null;
  }
  if (props.model.differs) {
    return (
      <Step title="3. Compare the fingerprint">
        <Notice tone="danger" icon="halt" title="Stop: do not continue" action={{ label: "Start again", onPress: props.onRestart }}>
          {`The fingerprint that answered at ${probe.url} is not the one on the worker's console. Something else may be answering at that address. Nothing was stored and no token was kept. Check the address and the network, make a new code on the worker, then start again.`}
        </Notice>
        <Fingerprint label="The fingerprint that answered (do not trust it)" value={probe.fingerprint} struck />
      </Step>
    );
  }
  return (
    <Step
      title="3. Compare the fingerprint"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button variant="danger" label="They differ" icon="close" onPress={props.onDiffer} />
          <Button label="They match" icon="check" disabled={props.codeLeft === 0} onPress={props.onMatch} />
        </>
      }
    >
      <Text>{`The worker at ${probe.url} answered with this fingerprint. Compare it, row by row, with the one on the worker's console. Go on only if every group is the same.`}</Text>
      <Fingerprint label="Fingerprint the worker answered with" value={probe.fingerprint} />
      <KeyValue
        columns="line"
        items={[
          { label: "Host name", value: probe.hostname, mono: true },
          { label: "Node id", value: probe.node_id, mono: true },
          { label: "Version", value: probe.version, mono: true },
          { label: "OS", value: probe.os },
          { label: "Code", value: codeWords(props.codeLeft) },
        ]}
      />
      {props.codeLeft === 0 ? <CodeExpired {...props} /> : null}
    </Step>
  );
}

function CodeExpired(props: AddWorkerViewProps) {
  return (
    <Notice tone="warning" title="The code expired" action={{ label: "Start again", onPress: props.onRestart }}>
      A code lasts at most 15 minutes and works once. Make a new one at the worker's console with vth nodes pair-code.
    </Notice>
  );
}

function Scope(props: AddWorkerViewProps) {
  const { model } = props;
  const probe = model.probe;
  if (!probe) {
    return null;
  }
  const expired = props.codeLeft === 0;
  const nameError = model.tried || model.name.trim() !== "" ? addNameProblem(model) : null;
  return (
    <Step
      title="4. Scope and name"
      actions={
        <>
          <Button variant="secondary" label="Back" icon="chevronLeft" onPress={props.onBack} />
          <Button label="Add worker" icon="plus" kind="write" busy={props.busy === "add"} disabled={expired || addNameProblem(model) !== null} onPress={props.onAdd} />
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
        <AllowList label={`${model.name.trim() || probe.hostname} may`} items={WORKER_MAY} />
        <AllowList label="Never" items={WORKER_NEVER} refused />
      </Grid>
      <TextField
        label="Name"
        value={model.name}
        onChange={props.onName}
        mono
        autoComplete="off"
        maxLength={NAME_MAX}
        hint={`From its host name, ${probe.hostname}. It names the worker in lists, placement lines and vth nodes.`}
        error={nameError ?? undefined}
      />
      {expired ? <CodeExpired {...props} /> : null}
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
        <Text>{`The main stored its token and pinned its fingerprint. It reads what ${added.name} has ready (datasets and plugins) at its next check, within 30 s.`}</Text>
        <Stack direction="row" gap={2} wrap>
          <Button label={`Open ${added.name}`} icon="arrowRight" onPress={() => props.onOpenWorker(added.id)} />
          <Button variant="secondary" label="Back to Workers" onPress={props.onWorkers} />
          <Button variant="ghost" label="Add another" icon="plus" onPress={props.onRestart} />
        </Stack>
      </Stack>
    </Card>
  );
}

import type { StrategyShow } from "../../design/contract/strategies";
import { Badge, Button, Dialog, Heading, Notice, Stack, Text, TextField } from "../../design/primitives";
import { MetricBlocks } from "../strategy-shared/MetricBlocks";
import { WarningList } from "../strategy-shared/WarningList";
import { dayText, gateName, gateWord, versionName, warningSummary } from "../strategy-shared/words";
import { endProblem, orderValueProblem, type DetailDialog } from "./model";

// The two forms of the detail: Refit (a job with an end date) and Start paper (`paper start --strategy NAME@V
// --max-order-value N`, on the simulated account, with the gates a paper session asks for, Spec 40 section 10.3).

export interface RefitDialogProps {
  dialog: Extract<DetailDialog, { kind: "refit" }>;
  dataset: { id: string; start: string; end: string };
  onWrite: (text: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function RefitDialog({ dialog, dataset, onWrite, onClose, onConfirm }: RefitDialogProps) {
  const problem = dialog.tried ? endProblem(dialog.end, dataset) : null;
  return (
    <Dialog
      title={`Refit ${dialog.ref}`}
      onClose={onClose}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={onClose} />
          <Button label="Refit" onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>The same candidates, sources, parameters, profile and settings, on today's engine, with data up to the day you give and no holdout.</Text>
        <TextField
          label="Data up to"
          value={dialog.end}
          onChange={onWrite}
          mono
          placeholder="YYYY-MM-DD"
          hint={`${dataset.id} has data from ${dataset.start} to ${dataset.end}.`}
          error={problem ?? undefined}
        />
        <Text size="sm" tone="muted">The fit opens in the builder's results. Saving it there makes the next version; no account changes by itself.</Text>
      </Stack>
    </Dialog>
  );
}

export interface StartPaperDialogProps {
  dialog: Extract<DetailDialog, { kind: "paper" }>;
  show: StrategyShow;
  onWrite: (text: string) => void;
  onClose: () => void;
  onConfirm: () => void;
  onReproduce: () => void;
}

function GateLine({ name, ok, detail }: { name: string; ok: boolean; detail: string }) {
  return (
    <Stack direction="row" gap={2} align="baseline" wrap>
      <Badge label={gateWord(ok)} tone={ok ? "success" : "danger"} icon={ok ? "check" : "alert"} />
      <Text weight="medium">{name}</Text>
      <Text size="sm" tone="muted">{detail}</Text>
    </Stack>
  );
}

export function StartPaperDialog({ dialog, show, onWrite, onClose, onConfirm, onReproduce }: StartPaperDialogProps) {
  const { version, reproduced } = show;
  const ref = versionName(version.strategy, version.version);
  const passed = reproduced?.ok === true;
  // One session per version at a time: a second would write the same state.
  const running = show.paper.find((session) => session.version === version.version && session.state !== "stopped");
  const problem = dialog.tried ? orderValueProblem(dialog.value) : null;
  const limits = orderValueProblem(dialog.value) === null;
  return (
    <Dialog
      title={`Start paper: ${ref}`}
      size="wide"
      onClose={onClose}
      dismissible={!dialog.sending}
      actions={
        <>
          <Button label="Cancel" variant="secondary" disabled={dialog.sending} onPress={onClose} />
          <Button label="Start paper" busy={dialog.sending} disabled={!passed || running !== undefined} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label="Simulated" tone="info" icon="shield" />
          <Text size="sm" tone="muted">A paper session trades a simulated account: no order reaches a venue.</Text>
        </Stack>
        <Text>
          {`The session runs ${ref} on the feed of ${version.data.dataset}, kept current while it runs, under the profile ${version.profile.id}. Another version is another session.`}
        </Text>
        {running ? (
          <Notice tone="info" title={`${running.session} already runs ${ref}`}>
            {`Started ${dayText(running.since)}. Stop it on Paper before a new session of this version.`}
          </Notice>
        ) : null}
        {dialog.error ? (
          <Notice tone="danger" title="The session did not start">
            {dialog.error}
          </Notice>
        ) : null}
        <Stack gap={1} align="start">
          <Heading level={3}>Gates for a paper session</Heading>
          <GateLine
            name={gateName("reproducible")}
            ok={passed}
            detail={reproduced ? `${reproduced.run} on ${reproduced.engine_version}, ${dayText(reproduced.at)}${reproduced.ok ? "" : ": the numbers differ"}` : `no reproduce of ${ref} yet`}
          />
          {passed ? null : <Button label="Reproduce" context={ref} variant="secondary" size="sm" onPress={onReproduce} />}
          <GateLine name={gateName("results_shown")} ok detail={`below: ${warningSummary(version.warnings).toLowerCase()}`} />
          <GateLine name={gateName("limits")} ok={limits} detail={limits ? `largest order ${dialog.value.trim()}` : "give the largest order below"} />
          <Text size="sm" tone="muted">Approval: you, recorded when you start the session.</Text>
        </Stack>
        <TextField
          label="Largest order (--max-order-value)"
          value={dialog.value}
          onChange={onWrite}
          mono
          inputMode="decimal"
          readOnly={dialog.sending}
          error={problem ?? undefined}
          hint={`An order above this is not sent. In the currency of the profile ${version.profile.id}.`}
        />
        <Stack gap={2}>
          <Heading level={3}>{`Results of ${ref}`}</Heading>
          <MetricBlocks metrics={version.metrics} />
          <WarningList warnings={version.warnings} />
        </Stack>
      </Stack>
    </Dialog>
  );
}

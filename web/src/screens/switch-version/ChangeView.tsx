import type { SlotChoice } from "../../api/liveSlot";
import type { ScreenState } from "../../design/contract/common";
import type { AssignPreview } from "../../design/contract/strategies";
import { Button, Dialog, Notice, Stack, StepLine, Text, useDevice, type StepLineItem } from "../../design/primitives";
import { Assigned, Assigning, ModeStep, PickStep, Refused, ReviewStep, SourceStep, TargetStep } from "./ChangeSteps";
import {
  CHANGE_STEPS,
  STEP_NAME,
  nextStep,
  previousStep,
  reviewSentence,
  stepBlockedText,
  stepOfText,
  stepReady,
  type ChangeStep,
  type ChangeUi,
  type RunAccount,
  type RunSource,
} from "./run";

// The change flow of the account's Run slot: Source, Pick, Target, Mode, Review, then `strategies assign --confirm` with
// the review's preview id. One dialog, one level: it closes on a press outside and on Escape, unless the assign is on its
// way. It is the PC's, as the switch is: the tablet and the phone only say so.

export interface ChangeViewProps {
  account: RunAccount;
  /** What the picker found for the source and the words typed. */
  choices: ScreenState<SlotChoice[]>;
  /** The preview of the review step (`strategies assign KEY NAME@V`). */
  preview: ScreenState<AssignPreview | null>;
  /** Why a portfolio cannot be chosen, in the words of `live slot`. */
  laterReason: string | null;
  /** Draw the picker's list open (a test). */
  listOpen?: boolean | undefined;
  /** The pick, kept by the container: a later search may not list it. */
  picked: SlotChoice | null;
  ui: ChangeUi;
  shownOrders: number;
  onSource: (source: RunSource) => void;
  onQuery: (value: string) => void;
  onPick: (name: string) => void;
  onType: (value: string) => void;
  onGo: (step: ChangeStep) => void;
  onAssign: () => void;
  /** After a refusal: back to the review, with a new preview. */
  onAgain: () => void;
  onRetryChoices: () => void;
  onRetryPreview: () => void;
  onMoreOrders: () => void;
  onClose: () => void;
}

function stepLine(ui: ChangeUi, choice: SlotChoice | null, account: RunAccount): StepLineItem[] {
  const at = CHANGE_STEPS.indexOf(ui.step);
  return CHANGE_STEPS.map((id, index) => {
    const earlier = index < at;
    const reachable = index <= at || CHANGE_STEPS.slice(0, index).every((step) => stepReady(step, ui, choice, account));
    return {
      id,
      label: STEP_NAME[id],
      note: earlier ? "Done" : index === at ? "Now" : reachable ? "Next" : "Not yet",
      state: earlier ? "done" : reachable ? "todo" : "locked",
    };
  });
}

export function ChangeView(props: ChangeViewProps) {
  const { account, ui, onClose, onGo, onAssign } = props;
  const { platform } = useDevice();
  const title = `Change what runs on ${account.key}`;

  if (platform === "app") {
    return (
      <Dialog title={title} onClose={onClose} actions={<Button variant="secondary" label="Close" onPress={onClose} />}>
        <Notice tone="info" icon="monitor" title="Change what runs on the PC">
          {`Open ${account.key} in the PC app to choose what it runs.`}
        </Notice>
      </Dialog>
    );
  }

  const choice = props.picked;
  const previewOk = props.preview.data?.ok === true;
  const ready = stepReady(ui.step, ui, choice, account, previewOk);
  const blocked = stepBlockedText(ui.step, ui, choice, account);
  const busy = ui.phase === "assigning";
  const over = ui.phase === "assigned";
  const last = ui.step === "review";

  const body =
    busy ? (
      <Assigning />
    ) : over && ui.done ? (
      <Assigned preview={ui.done} />
    ) : ui.phase === "failed" ? (
      <Stack gap={3}>
        <Refused ui={ui} onAgain={props.onAgain} />
        {choice ? <Text size="sm" tone="muted">{reviewSentence(choice, account)}</Text> : null}
      </Stack>
    ) : ui.step === "source" ? (
      <SourceStep ui={ui} laterReason={props.laterReason} onSource={props.onSource} />
    ) : ui.step === "pick" ? (
      <PickStep ui={ui} choices={props.choices} picked={choice} open={Boolean(props.listOpen)} onQuery={props.onQuery} onPick={props.onPick} onRetryChoices={props.onRetryChoices} />
    ) : !choice ? (
      <Notice tone="info" title="Nothing is chosen yet">Go back to Pick and choose what runs.</Notice>
    ) : ui.step === "target" ? (
      <TargetStep choice={choice} />
    ) : ui.step === "mode" ? (
      <ModeStep choice={choice} account={account} />
    ) : (
      <ReviewStep
        ui={ui}
        choice={choice}
        account={account}
        preview={props.preview}
        shownOrders={props.shownOrders}
        onMoreOrders={props.onMoreOrders}
        onRetryPreview={props.onRetryPreview}
        onType={props.onType}
      />
    );

  const actions = over ? (
    <Button variant="primary" label="Done" onPress={onClose} />
  ) : (
    <>
      <Button variant="secondary" label="Cancel" disabled={busy} onPress={onClose} />
      {ui.step !== "source" ? <Button variant="secondary" label="Back" disabled={busy} onPress={() => onGo(previousStep(ui.step))} /> : null}
      {last ? (
        <Button variant="primary" label={busy ? "Assigning..." : "Assign"} context={account.key} busy={busy} disabled={!ready || busy || ui.phase === "failed"} onPress={onAssign} />
      ) : (
        <Button variant="primary" label="Next" disabled={!ready || busy} onPress={() => onGo(nextStep(ui.step))} />
      )}
    </>
  );

  return (
    <Dialog
      title={title}
      size="wide"
      onClose={onClose}
      dismissible={!busy}
      note={over || busy ? undefined : blocked && ui.phase === "editing" ? <Text weight="medium" tone="danger">{blocked}</Text> : undefined}
      actions={actions}
    >
      <Stack gap={4}>
        {over || busy || ui.phase === "failed" ? null : (
          <Stack gap={1}>
            <Text size="sm" tone="muted">{stepOfText(ui.step)}</Text>
            <StepLine label="Steps of the change" steps={stepLine(ui, choice, account)} current={ui.step} onPick={(id) => onGo(id as ChangeStep)} />
          </Stack>
        )}
        {body}
      </Stack>
    </Dialog>
  );
}

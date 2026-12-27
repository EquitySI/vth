import { Fragment, type ComponentProps, type ReactNode } from "react";
import { useT } from "../../design/i18n";
import { BottomSheet, Button, Dot, GroupList, Notice, Spinner, Stack, Text, TextField } from "../../design/primitives";
import { formatHostPort } from "../../features/pair/link";
import { canNext, layoutOf, nameProblem, type PairAction } from "../../features/pair/state";
import { addressText, codeText } from "../../features/pair/words";
import type { PairState } from "../pair/PairView";
import { BADGE_TONE, Confirmations, PairFailure } from "../pair/parts";

// "Pair a computer" as a sheet (/computers?pair=1): type the address and the code the computer shows; check the address; wait;
// done. The steps and the rules are those of the Pair page (features/pair/state.ts). Nothing is sent before the check. There
// is no camera and no picture code (Spec 30 section 12.1), so the sheet opens at the form.
//
// One sheet for all steps: a step says what stands in it. A sheet is a window of its own, and iOS leaves one that is taken away
// while it still slides in over the page, unseen, where it takes every tap. The computer can answer sooner than that.

/** What a step puts into the sheet. */
type Step = Omit<ComponentProps<typeof BottomSheet>, "onClose">;

export interface PairSheetViewProps extends PairState {
  /** The name of the paired computer at this address: the new pairing takes its place. */
  known: string | null;
  onChange: (action: PairAction) => void;
  onPair: () => void;
  onCancel: () => void;
  /** Paired: turn the app to it. */
  onUse: () => void;
  onClose: () => void;
}

export function PairSheetView(props: PairSheetViewProps) {
  const t = useT();
  const { state, onClose } = props;
  const step = state.step === "pairing" ? "waiting" : layoutOf(state);
  const { children, ...sheet } = STEPS[step](props, t);
  return (
    <BottomSheet {...sheet} onClose={onClose}>
      <Fragment key={step}>{children}</Fragment>
    </BottomSheet>
  );
}

const STEPS = { form, check, waiting, paired };
type Translate = ReturnType<typeof useT>;

function form({ state, onChange }: PairSheetViewProps, t: Translate): Step {
  const expired = state.error?.kind === "CODE" && state.error.answer === "expired";
  return {
    title: "Pair a computer",
    footer: <Button variant="primary" fill label="Next" disabled={!canNext(state)} onPress={() => onChange({ type: "next" })} />,
    children: (
      <Stack gap={4}>
        {expired ? (
          <Notice tone="warning" title="The code has expired">
            Press Pair a phone on the computer again and type the new one.
          </Notice>
        ) : (
          <Text tone="muted">On the computer, open Devices and press Pair a phone. It shows an address and a code.</Text>
        )}
        <TextField
          label={t("Address")}
          value={state.address_text}
          onChange={(text) => onChange({ type: "address", text })}
          placeholder="100.101.102.103:8765"
          hint="The link, or just the address and the port."
          error={addressText(state.error)}
          inputMode="url"
          autoComplete="url"
          mono
        />
        <TextField label={t("Code")} value={state.code} onChange={(text) => onChange({ type: "code", text })} hint="8 letters and numbers, like ABCD-EFGH." error={codeText(state.error)} autoComplete="one-time-code" maxLength={9} large mono />
      </Stack>
    ),
  };
}

function check(props: PairSheetViewProps, t: Translate): Step {
  const { state, badge, known, canPair, lockSeconds, onChange, onPair } = props;
  const { target } = state;
  if (!target || !badge) {
    return form(props, t);
  }
  const below: ReactNode = badge.subtitle ? <Text tone="muted">{badge.subtitle}</Text> : undefined;
  const tone = BADGE_TONE[badge.color];
  return {
    title: "Check the address",
    back: () => onChange({ type: "back" }),
    footer: <Button variant="primary" fill icon="link" label="Pair" disabled={!canPair} onPress={onPair} />,
    children: (
      <Stack gap={4}>
        <PairFailure state={state} lockSeconds={lockSeconds} />
        {state.error || lockSeconds > 0 ? null : <Text tone="muted">Is this the address the computer shows? Nothing has been sent yet.</Text>}
        <GroupList
          label="The computer"
          rows={[
            { id: "address", title: formatHostPort(target.host, target.port), mono: true, second: target.name ?? undefined, wrap: true },
            { id: "network", title: badge.badge, lead: <Dot tone={tone === "default" ? "muted" : tone} label="" bare />, below },
          ]}
        />
        {known ? <Text tone="muted">{`It is paired already, as ${known}. The new pairing takes its place.`}</Text> : null}
        <Confirmations {...props} onAck={(checked) => onChange({ type: "ack", checked })} onFingerprint={(checked) => onChange({ type: "fp-confirm", checked })} />
        <TextField
          label={t("Name of this device")}
          value={state.device_name}
          onChange={(text) => onChange({ type: "device-name", text })}
          hint="How the computer lists it."
          error={nameProblem(state.device_name) ?? undefined}
          autoComplete="name"
        />
      </Stack>
    ),
  };
}

function waiting({ state, onCancel }: PairSheetViewProps): Step {
  const { target } = state;
  return {
    title: "Pairing",
    footer: <Button variant="secondary" fill label="Cancel" onPress={onCancel} />,
    children: (
      <Stack gap={4} align="center">
        <Spinner label="Pairing" />
        <Text weight="medium" align="center">
          {`Waiting for ${target ? (target.name ?? formatHostPort(target.host, target.port)) : "the computer"}`}
        </Text>
        <Text tone="muted" align="center" announce>
          {state.slow ? "Still working... The computer has not answered yet. The code was sent once." : "The code was sent. The computer answers in a few seconds."}
        </Text>
      </Stack>
    ),
  };
}

function paired({ state, onUse, onClose }: PairSheetViewProps): Step {
  return {
    title: "Paired",
    footer: (
      <Stack gap={3}>
        <Button variant="primary" fill icon="check" label="Use it now" onPress={onUse} />
        <Button variant="secondary" fill label="Done" onPress={onClose} />
      </Stack>
    ),
    children: (
      <Notice tone="success" title={`Paired with ${state.paired?.name ?? "the computer"}`}>
        {`It lists this device as ${state.device_name.trim()}. You can revoke it in Devices there at any time.`}
      </Notice>
    ),
  };
}

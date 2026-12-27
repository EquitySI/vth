import type { ReactNode } from "react";
import { useT } from "../../design/i18n";
import { AppPage, Badge, Button, Card, EmptyState, KeyValue, Notice, Screen, Spinner, Stack, Text, TextField, WindowFrame } from "../../design/primitives";
import { KeyboardRoom } from "../../design/primitives/keyboard";
import { layout } from "../../design/tokens/tokens";
import { formatHostPort } from "../../features/pair/link";
import { canNext, layoutOf, nameProblem, type PairAction } from "../../features/pair/state";
import { addressText, codeText } from "../../features/pair/words";
import { BADGE_TONE, Confirmations, PairFailure } from "./parts";
import type { Pairing } from "./usePairing";

// S-30: Pair with a PC (Spec 30 section 12.8), the page of a device with no computer. One column: the address the PC shows and
// the code typed here, then a step that asks the person to check the address (and to compare the fingerprint of an encrypted
// link) before anything is sent, then the answer. A pure view of features/pair/state.ts.

export type PairState = Omit<Pairing, "dispatch" | "pair" | "cancel">;

export interface PairViewProps extends PairState {
  /** Why the device has no computer: it was unpaired there, or its key is gone. */
  reason: string | null;
  /** The name of the paired computer at this address: the new pairing takes its place. */
  known: string | null;
  onChange: (action: PairAction) => void;
  onPair: () => void;
  /** Paired: to the app's first page. */
  onHome: () => void;
  /** Back to the app, when it has a computer. */
  onBack?: (() => void) | undefined;
}

export function PairView(props: PairViewProps) {
  const { state, reason, onBack } = props;
  const shape = layoutOf(state);
  return (
    <AppPage>
      {/* An iPhone's keyboard lies over the page. What it covers is given up, so the last field and the button scroll above it. */}
      <KeyboardRoom style={{ flex: 1, minHeight: 0 }}>
        <WindowFrame width={layout.sheet}>
          <Screen
            title="Pair with a PC"
            large
            subtitle={shape === "paired" ? undefined : "Pairing links this phone to a PC you run Vector Trading on."}
            back={onBack && state.step !== "pairing" ? { label: "Back", onPress: onBack } : undefined}
          >
            {shape === "paired" ? (
              <Paired {...props} />
            ) : (
              <Stack gap={4}>
                {reason ? <Notice tone="danger" title={reason} /> : null}
                {shape === "check" ? <Check {...props} /> : <Form {...props} first={!reason && !onBack} />}
              </Stack>
            )}
          </Screen>
        </WindowFrame>
      </KeyboardRoom>
    </AppPage>
  );
}

function Form({ state, onChange, first }: PairViewProps & { first: boolean }) {
  const t = useT();
  return (
    <Stack gap={4}>
      {first ? <Text weight="medium">This device is not paired yet</Text> : null}
      <Text tone="muted">
        On your PC, open Devices and press Pair a phone. It shows an address and a code. Type them here. Nothing is sent until you check the address on the next step.
      </Text>
      <TextField
        label={t("Address shown on your PC")}
        value={state.address_text}
        onChange={(text) => onChange({ type: "address", text })}
        placeholder="100.101.102.103:8765"
        hint="The link, or just the address and the port."
        error={addressText(state.error)}
        inputMode="url"
        autoComplete="url"
        mono
      />
      <TextField
        label={t("Code")}
        value={state.code}
        onChange={(text) => onChange({ type: "code", text })}
        hint="8 letters and numbers, like ABCD-EFGH. Capitals or not, with or without the dash."
        error={codeText(state.error)}
        autoComplete="one-time-code"
        maxLength={9}
        large
        mono
      />
      <TextField label={t("Name of this phone")} value={state.device_name} onChange={(text) => onChange({ type: "device-name", text })} hint="How the PC lists this phone." autoComplete="name" />
      <Button label="Next" icon="arrowRight" fill disabled={!canNext(state)} onPress={() => onChange({ type: "next" })} />
    </Stack>
  );
}

function Check(props: PairViewProps) {
  const t = useT();
  const { state, badge, known, canPair, lockSeconds, onChange, onPair } = props;
  const { target } = state;
  if (!target || !badge) {
    return null;
  }
  const pairing = state.step === "pairing";
  const progress: ReactNode = !pairing ? (
    <Text tone="muted" size="sm">
      Nothing has been sent yet. Pair sends the code to this address only.
    </Text>
  ) : state.slow ? (
    <Stack direction="row" gap={2} align="start">
      <Spinner label="Pairing" />
      <Text tone="muted">Still working... The PC has not answered yet. Pair was sent once; do not press it again.</Text>
    </Stack>
  ) : (
    <Text tone="muted" size="sm">
      Pairing with the PC...
    </Text>
  );
  return (
    <Stack gap={4}>
      <PairFailure state={state} lockSeconds={lockSeconds} />
      <Card title="Check that this is the address on your PC">
        <Stack gap={3}>
          <KeyValue
            columns={1}
            items={[
              ...(target.name ? [{ label: "Server", value: target.name }] : []),
              {
                label: "Address",
                value: (
                  <Text size="lg" weight="bold">
                    {formatHostPort(target.host, target.port)}
                  </Text>
                ),
              },
              {
                label: "Network",
                value: (
                  <Stack gap={1} align="start">
                    <Badge label={badge.badge} tone={BADGE_TONE[badge.color]} />
                    {badge.subtitle ? (
                      <Text size="sm" tone="muted">
                        {badge.subtitle}
                      </Text>
                    ) : null}
                  </Stack>
                ),
              },
              { label: "Code", value: state.code, mono: true },
            ]}
          />
          {known ? <Text tone="muted">{`It is paired already, as ${known}. The new pairing takes its place.`}</Text> : null}
          <Confirmations {...props} disabled={pairing} onAck={(checked) => onChange({ type: "ack", checked })} onFingerprint={(checked) => onChange({ type: "fp-confirm", checked })} />
        </Stack>
      </Card>
      <TextField
        label={t("Name of this phone")}
        value={state.device_name}
        onChange={(text) => onChange({ type: "device-name", text })}
        hint="How the PC lists this phone."
        error={nameProblem(state.device_name) ?? undefined}
        disabled={pairing}
        autoComplete="name"
      />
      <Stack gap={2}>
        <Button label="Pair" icon="phone" fill busy={pairing} disabled={!pairing && !canPair} onPress={onPair} />
        {progress}
        <Button variant="ghost" label="Change the address or the code" fill disabled={pairing} onPress={() => onChange({ type: "back" })} />
      </Stack>
    </Stack>
  );
}

function Paired({ state, onHome }: PairViewProps) {
  return (
    <EmptyState icon="check" title={`Paired with ${state.paired?.name ?? "the computer"}`} action={{ label: "Open the Feed", onPress: onHome }}>
      {`This phone is listed on the PC as ${state.device_name.trim()}. You can revoke it from Devices on the PC at any time.`}
    </EmptyState>
  );
}

import {
  AppPage,
  Badge,
  Button,
  Card,
  Checkbox,
  KeyValue,
  Notice,
  Screen,
  Stack,
  Text,
  TextField,
  WindowFrame,
  type Tone,
} from "../../design/primitives";
import { layout } from "../../design/tokens/tokens";
import { formatFingerprint } from "../../api/tls";
import { getEncryptionBadge } from "../../connection/address";
import { formatHostPort } from "../../features/pair/link";
import { validDeviceName, type PairState } from "../../features/pair/state";
import { usePairStrings } from "../../features/pair/strings";
import { useI18n } from "../../i18n";

// S-30: Pair with a PC (Spec 30 section 12.8). One column: the address the PC shows and the code typed on this
// phone, then a step that asks the person to check the address (and, for an encrypted link, to compare the
// certificate fingerprint by eye) before anything is sent, then the answer. A pure view of the state of
// features/pair/state.ts.

const TONE: Record<"neutral" | "green" | "amber" | "red", Tone> = {
  neutral: "default",
  green: "success",
  amber: "warning",
  red: "danger",
};

export interface PairViewProps {
  state: PairState;
  /** Shown above the form: the PC revoked this phone, or the link that was opened is not usable. */
  notice: string | null;
  /** The server name of the pairing this one replaces. */
  replaces: string | null;
  /** Seconds left of the PC's pairing lock; Pair waits for 0. */
  lockSeconds: number;
  fingerprintConfirmed: boolean;
  /** The fingerprint of the link, normalized, when the link carries a usable one. */
  fingerprint: string | null;
  canPair: boolean;
  onAddress: (text: string) => void;
  onCode: (text: string) => void;
  onDeviceName: (text: string) => void;
  onAck: (checked: boolean) => void;
  onFingerprintConfirmed: (checked: boolean) => void;
  onNext: () => void;
  onBack: () => void;
  onPair: () => void;
  canNext: boolean;
  /** The message under the Address field and the Code field. */
  addressError: string | null;
  codeError: string | null;
  /** The message of a failed pairing request on the confirm step. */
  confirmError: string | null;
  /** True from the press of Pair until the PC answers. */
  busy: boolean;
  /** True on the confirm step (a target was accepted). */
  confirming: boolean;
}

export function PairView(props: PairViewProps) {
  const s = usePairStrings();
  const { t } = useI18n();
  return (
    <AppPage>
      <WindowFrame width={layout.sheet}>
        <Screen title={s.title} large subtitle={t.pair.subtitle}>
          <Stack gap={4}>
            {props.notice ? (
              <Notice tone="danger" title={props.notice} />
            ) : null}
            {props.confirming && props.state.target ? <Confirm {...props} /> : <Enter {...props} />}
          </Stack>
        </Screen>
      </WindowFrame>
    </AppPage>
  );
}

function Enter({ state, onAddress, onCode, onDeviceName, onNext, canNext, addressError, codeError }: PairViewProps) {
  const s = usePairStrings();
  return (
    <Stack gap={4}>
      <Text tone="muted">{s.intro}</Text>
      <TextField
        label={s.addressLabel}
        value={state.address_text}
        onChange={onAddress}
        placeholder="100.101.102.103:8765"
        hint={s.addressHint}
        error={addressError ?? undefined}
        inputMode="url"
        autoComplete="url"
        mono
      />
      <TextField
        label={s.codeLabel}
        value={state.code}
        onChange={onCode}
        hint={s.codeHint}
        error={codeError ?? undefined}
        autoComplete="one-time-code"
        maxLength={9}
        large
        mono
      />
      <TextField
        label={s.nameLabel}
        value={state.device_name}
        onChange={onDeviceName}
        autoComplete="name"
      />
      <Button label={s.next} icon="arrowRight" fill disabled={!canNext} onPress={onNext} />
    </Stack>
  );
}

function Confirm(props: PairViewProps) {
  const {
    state,
    replaces,
    lockSeconds,
    fingerprint,
    fingerprintConfirmed,
    canPair,
    busy,
    confirmError,
    onDeviceName,
    onAck,
    onFingerprintConfirmed,
    onBack,
    onPair,
  } = props;
  const s = usePairStrings();
  const { t } = useI18n();
  const words = t.pair;
  const target = state.target;
  if (!target) {
    return null;
  }
  const badge = getEncryptionBadge(target.host, target.scheme, target.fp ?? undefined);
  const nameError = validDeviceName(state.device_name) ? undefined : s.nameProblem;
  return (
    <Stack gap={4}>
      {confirmError ? (
        <Notice tone="danger" title={confirmError} />
      ) : null}
      {lockSeconds > 0 ? (
        <Card tone="warning" title={words.tooManyWrongCodes(lockSeconds)}>
          <Text tone="muted" size="sm">
            {s.lockedHint}
          </Text>
        </Card>
      ) : null}
      <Card title={s.checkTitle}>
        <Stack gap={3}>
          <KeyValue
            columns={1}
            items={[
              { label: s.server, value: target.name || target.host },
              {
                label: s.address,
                value: (
                  <Text size="lg" weight="bold">
                    {formatHostPort(target.host, target.port)}
                  </Text>
                ),
              },
              {
                label: s.network,
                value: (
                  <Stack gap={1} align="start">
                    <Badge label={badge.badge} tone={TONE[badge.color]} />
                    {badge.subtitle ? (
                      <Text size="sm" tone="muted">
                        {badge.subtitle}
                      </Text>
                    ) : null}
                  </Stack>
                ),
              },
              { label: s.codeLabel, value: state.code, mono: true },
            ]}
          />
          {replaces ? (
            <Notice tone="warning" title={words.replacesPairingWith(replaces)} />
          ) : null}
          {badge.requiresConfirm ? (
            <Checkbox
              label={words.understandUnencrypted}
              checked={state.public_ack}
              disabled={busy}
              onChange={onAck}
            />
          ) : null}
          {target.scheme === "https" ? (
            <Stack gap={2}>
              <Text tone="muted" size="sm">
                {words.certFingerprint}
              </Text>
              {fingerprint ? (
                <Text variant="mono">{formatFingerprint(fingerprint)}</Text>
              ) : (
                <Text tone="danger" size="sm">
                  {words.invalidFingerprint}
                </Text>
              )}
              <Checkbox
                label={words.compareFingerprint}
                checked={fingerprintConfirmed}
                disabled={fingerprint === null || busy}
                onChange={onFingerprintConfirmed}
              />
            </Stack>
          ) : null}
        </Stack>
      </Card>
      <TextField
        label={s.nameLabel}
        value={state.device_name}
        onChange={onDeviceName}
        error={nameError}
        disabled={busy}
        autoComplete="name"
      />
      <Stack gap={2}>
        <Button label={s.pair} icon="phone" fill busy={busy} disabled={!busy && !canPair} onPress={onPair} />
        <Text tone="muted" size="sm">
          {busy ? s.sending : s.notSent}
        </Text>
        <Button variant="ghost" label={s.change} fill disabled={busy} onPress={onBack} />
      </Stack>
    </Stack>
  );
}

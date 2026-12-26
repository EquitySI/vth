import { formatFingerprint } from "../../api/tls";
import type { EncryptionBadge } from "../../connection/address";
import { Card, Checkbox, Notice, Stack, Text, type Tone } from "../../design/primitives";
import { formatHostPort } from "../../features/pair/link";
import type { PairState } from "../../features/pair/state";

// The parts of the check of an address that the Pair page and the pair sheet share: what went wrong with it, and what the
// person confirms before anything is sent.

export const BADGE_TONE: Readonly<Record<EncryptionBadge["color"], Extract<Tone, "default" | "success" | "warning" | "danger">>> = {
  neutral: "default",
  green: "success",
  amber: "warning",
  red: "danger",
};

/** What went wrong with the address that was confirmed; the errors of the form are under their fields. */
export function PairFailure({ state, lockSeconds }: { state: PairState; lockSeconds: number }) {
  const { error, target } = state;
  if (lockSeconds > 0) {
    return (
      <Card tone="warning" title="Too many wrong codes">
        <Stack gap={1}>
          <Text weight="bold" size="lg" variant="number">
            {`Try again in ${lockSeconds} s.`}
          </Text>
          <Text tone="muted" size="sm">
            Pairing is paused for this device so the code cannot be guessed. If the code on the computer has expired, make a new one there.
          </Text>
        </Stack>
      </Card>
    );
  }
  switch (error?.kind) {
    case "UNREACHABLE":
      return target ? (
        <Notice tone="danger" title={`Cannot reach ${formatHostPort(target.host, target.port)}.`}>
          Check that the computer is on and awake, that Vector Trading runs there, and that this device is on the same network or VPN.
        </Notice>
      ) : null;
    case "CERTIFICATE":
      return (
        <Notice tone="danger" title="This is not the computer of the link">
          It showed another certificate, so the code was not sent. Make a new link on the computer and open it here.
        </Notice>
      );
    case "REFUSED":
      return (
        <Notice tone="danger" title="The computer did not accept the pairing">
          {error.message}
        </Notice>
      );
    case "FAILED":
      return (
        <Notice tone="danger" title="The pairing did not finish">
          {error.message}
        </Notice>
      );
    default:
      return null;
  }
}

export interface ConfirmationsProps {
  state: PairState;
  badge: EncryptionBadge | null;
  fingerprint: string | null;
  disabled?: boolean | undefined;
  onAck: (checked: boolean) => void;
  onFingerprint: (checked: boolean) => void;
}

/** What the person ticks before Pair: that a public address is open, and that the fingerprint of an encrypted link is the one
 * the computer shows. */
export function Confirmations({ state, badge, fingerprint, disabled, onAck, onFingerprint }: ConfirmationsProps) {
  return (
    <>
      {badge?.requiresConfirm ? (
        <Checkbox
          label="I understand the traffic is not encrypted"
          hint="Anyone between this device and the computer can read what is sent, including the code."
          checked={state.public_ack}
          disabled={disabled}
          onChange={onAck}
        />
      ) : null}
      {state.target?.scheme === "https" ? (
        <Stack gap={2}>
          <Text tone="muted" size="sm">
            Certificate fingerprint (SHA-256)
          </Text>
          {fingerprint ? (
            <Text variant="mono">{formatFingerprint(fingerprint)}</Text>
          ) : (
            <Text tone="danger" size="sm">
              This encrypted link has no valid certificate fingerprint.
            </Text>
          )}
          <Checkbox label="I compared this fingerprint with the one shown on the computer." checked={state.fp_confirmed} disabled={disabled || fingerprint === null} onChange={onFingerprint} />
        </Stack>
      ) : null}
    </>
  );
}

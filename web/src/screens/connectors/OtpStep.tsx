import { useEffect, useState } from "react";
import { Button, Notice, Select, Stack, Text, TextField } from "../../design/primitives";
import { formatCountdown } from "../shared/format";
import { canResend, secondsLeft, wayLabel, type CodeEntry } from "./otp";

// The step that asks for a code: how it was sent, the field for it, how long it lives and Resend. The buttons that finish
// the step (Verify, Cancel) are the dialog's own. Wrong and expired codes say so in words and in place. The code is typed
// into this field only: it is never echoed, logged or kept once the dialog closes.

export interface OtpStepProps {
  entry: CodeEntry;
  /** Who is asking: "DNSE" or "fake-otp:desk". */
  subject: string;
  onWay: (way: string) => void;
  onCode: (value: string) => void;
  onResend: () => void;
}

/** The clock of the countdown: a second at a time while the step is open. */
export function useSecond(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function OtpStep({ entry, subject, onWay, onCode, onResend }: OtpStepProps) {
  const now = useSecond();
  const left = secondsLeft(entry, now);
  const { challenge } = entry;
  const ended = left === 0;
  const way = wayLabel(challenge, entry.way);
  const send = challenge.sendable && !entry.sent;
  return (
    <Stack gap={3}>
      <Text>
        {send
          ? `${subject} asks for a ${challenge.digits}-digit code. Choose how it is sent and press Send code, or type the code your app shows.`
          : challenge.ways.length > 0
            ? `${subject} sent a ${challenge.digits}-digit code by ${way}. Type it to finish.`
            : `${subject} asks for a ${challenge.digits}-digit code. Type it to finish.`}
      </Text>
      {challenge.hint ? <Text size="sm" tone="muted">{challenge.hint}</Text> : null}
      {entry.resent && !ended ? (
        <Notice tone="success" title="A new code was sent">
          {`It was sent by ${way}. The old code no longer works.`}
        </Notice>
      ) : null}
      {ended ? (
        <Notice tone="warning" title="The code expired">
          A code works for a short time only. Press Resend to get a new one.
        </Notice>
      ) : null}
      {entry.wrong ? (
        <Notice tone="danger" title="The code was not accepted">
          {entry.wrong}
        </Notice>
      ) : null}
      <Stack direction="row" gap={3} align="end" wrap>
        <TextField
          label="Code"
          value={entry.code}
          onChange={onCode}
          placeholder={"0".repeat(challenge.digits)}
          mono
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={challenge.digits}
          disabled={entry.busy !== null || ended}
        />
        {challenge.ways.length > 1 ? (
          <Select label="Send the code by" value={entry.way} onChange={onWay} disabled={entry.busy !== null} options={challenge.ways.map((item) => ({ value: item.value, label: item.label }))} />
        ) : null}
        <Button
          variant="secondary"
          icon="refresh"
          label={send ? "Send code" : "Resend"}
          busy={entry.busy === "resend"}
          disabled={!canResend(entry, now)}
          onPress={onResend}
        />
      </Stack>
      {left === null || ended ? null : <Text size="sm" tone="muted">{`The code expires in ${formatCountdown(left)}.`}</Text>}
      {!challenge.sendable && !ended ? <Text size="sm" tone="muted">A new code can be asked for once this one expires.</Text> : null}
    </Stack>
  );
}

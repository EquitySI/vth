import type { PairCodeResult } from "../../design/contract/devices";
import { Button, Card, CodeDisplay, KeyValue, Notice, ProgressBar, Spinner, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCountdown } from "../shared/format";
import { secondsLeft } from "./devices";
import { LAPTOP_MAY, LAPTOP_MAY_NOT } from "./laptop";

// TODO(design-port: UX-10): the laptop pairing screen of the UX-10 design is not ready; this card is built plainly
// from the existing primitives and is replaced when the design is ported.

export interface LaptopPairCardProps {
  /** The laptop code on show, or null. */
  code: PairCodeResult | null;
  busy: boolean;
  /** The laptop that used the code just now. */
  paired: string | null;
  onPair: () => void;
  onDone: () => void;
}

/** The last minute of a code is drawn as a warning. */
const LAST_SECONDS = 60;

/** Pair a laptop: the address the laptop opens, the code it types and what it may do on this main. */
export function LaptopPairCard({ code, busy, paired, onPair, onDone }: LaptopPairCardProps) {
  const now = useNow();
  if (paired) {
    return (
      <Notice tone="success" title={`Paired: ${paired}`} action={{ label: "Done", onPress: onDone }}>
        {`The laptop's browser shows the workspace now. ${LAPTOP_MAY_NOT}`}
      </Notice>
    );
  }
  if (!code) {
    return (
      <Card title="Pair a laptop" actions={<Button variant="secondary" icon="plus" label="Pair a laptop" busy={busy} onPress={onPair} />}>
        <Text tone="muted">
          {`A laptop uses this workspace in its browser through the remote server. ${LAPTOP_MAY} ${LAPTOP_MAY_NOT}`}
        </Text>
      </Card>
    );
  }
  const left = secondsLeft(code, now);
  const address = code.link.replace(/\/$/, "");
  return (
    <Card title="Pair a laptop" tone="raised">
      <Stack gap={4}>
        <Text>On the laptop, open the address in a browser. It shows a sign-in page: type the code there.</Text>
        <KeyValue
          items={[
            { label: "Address", value: address, mono: true },
            ...(code.fp ? [{ label: "Certificate fingerprint", value: code.fp, mono: true }] : []),
          ]}
        />
        {code.fp ? (
          <Text size="sm" tone="muted">
            The certificate is self-signed, so the browser warns once. Before you go on, check that the fingerprint
            in the browser's certificate details is the one above.
          </Text>
        ) : null}
        {left === 0 ? (
          <Notice tone="warning" title="This code expired" action={{ label: "New code", onPress: onPair, variant: "primary" }}>
            A code works once and for 5 minutes.
          </Notice>
        ) : (
          <Stack gap={2}>
            <CodeDisplay label="Code, typed in the laptop's browser" value={code.code} />
            <ProgressBar
              label="Time left for this laptop code"
              value={Math.min(1, left / Math.max(1, code.ttl_seconds))}
              tone={left <= LAST_SECONDS ? "warning" : "accent"}
            />
            <Text size="sm" tone={left <= LAST_SECONDS ? "warning" : "muted"} variant="number">
              {`Expires in ${formatCountdown(left)}`}
            </Text>
            <Stack direction="row" gap={2} align="center">
              <Spinner label="Waiting for the laptop" />
              <Text size="sm" tone="muted">
                Waiting for the laptop.
              </Text>
            </Stack>
          </Stack>
        )}
        <Text size="sm" tone="muted">{`${LAPTOP_MAY} ${LAPTOP_MAY_NOT}`}</Text>
      </Stack>
    </Card>
  );
}

import { Button, Dialog } from "../../design/primitives";
import { OtpStep, useSecond } from "../connectors/OtpStep";
import { canVerify, type CodeEntry } from "../connectors/otp";

// Connect: some venues ask for a code after the stored credentials were sent. The step is the same one the Add connection
// dialog has; here it is a dialog of its own over the account page.

export interface ConnectDialogProps {
  accountKey: string;
  entry: CodeEntry;
  onWay: (way: string) => void;
  onCode: (value: string) => void;
  onResend: () => void;
  onVerify: () => void;
  onClose: () => void;
}

export function ConnectDialog({ accountKey, entry, onWay, onCode, onResend, onVerify, onClose }: ConnectDialogProps) {
  const now = useSecond();
  const ready = canVerify(entry, now);
  return (
    <Dialog
      title={`Connect ${accountKey}`}
      icon="shield"
      onClose={onClose}
      dismissible={entry.busy === null}
      // Ctrl or Cmd and Enter verifies, once every digit is there.
      onCommit={ready ? onVerify : undefined}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={entry.busy !== null} onPress={onClose} />
          <Button variant="primary" icon="check" label="Verify" busy={entry.busy === "verify"} disabled={!ready} onPress={onVerify} />
        </>
      }
    >
      <OtpStep entry={entry} subject={accountKey} onWay={onWay} onCode={onCode} onResend={onResend} />
    </Dialog>
  );
}

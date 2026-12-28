import { Button, Dialog, Notice, Stack, Text } from "../../design/primitives";

// Renew Home (UX11-34 and UX11-35, design agent-sessions-menu): a Home session is never deleted or renamed, only renewed. The old Home is kept as "Home until
// <date>", the new one is empty. The question, the wait and the failure share this dialog.

export interface RenewDialogProps {
  agent: string;
  /** The date the old Home is kept under: "2026-12-06". */
  until: string;
  phase: "confirm" | "renewing" | "failed";
  message: string | null;
  onConfirm: () => void;
  onClose: () => void;
}

export function RenewDialog({ agent, until, phase, message, onConfirm, onClose }: RenewDialogProps) {
  const busy = phase === "renewing";
  return (
    <Dialog
      title={`Renew the Home session of ${agent}?`}
      icon="refresh"
      onClose={onClose}
      dismissible={!busy}
      focusFirstAction
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={busy} onPress={onClose} />
          <Button label={phase === "failed" ? "Try again" : "Renew Home"} icon="refresh" busy={busy} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        {phase === "failed" ? (
          <Notice tone="danger" title="Home was not renewed">
            {message ?? "The PC did not answer."}
          </Notice>
        ) : null}
        <Text>{`The old Home is kept as "Home until ${until}". The new Home is empty, and ${agent} starts it fresh.`}</Text>
        <Text tone="muted">A Home session is never deleted or renamed, only renewed.</Text>
      </Stack>
    </Dialog>
  );
}

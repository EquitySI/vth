import type { Worker } from "../../design/contract/workers";
import { Button, Dialog, Stack, Text, TextField } from "../../design/primitives";
import { NAME_MAX, nameProblem, revokeArmed, revokeWarning, type WorkerAsk } from "./ask";

// Rename and Revoke of a worker, the same on the list and on its page. Both are the one dialog: Escape and a press on
// the page behind close them (layers.ts), and the focus goes back to what opened them.

export interface WorkerAskDialogProps {
  ask: WorkerAsk;
  worker: Worker | undefined;
  /** The names of the other machines that are not revoked, the main's included: a revoked worker's name is free. */
  taken: readonly string[];
  /** Jobs running on the worker now: the revoke's warning counts them. */
  running: number;
  /** The gallery draws the press on its way. */
  busy?: boolean | undefined;
  onName: (text: string) => void;
  onTyped: (text: string) => void;
  /** Save the name or revoke: the promise keeps the button busy. */
  onConfirm: () => unknown;
  onClose: () => void;
}

export function WorkerAskDialog({ ask, worker, taken, running, busy, onName, onTyped, onConfirm, onClose }: WorkerAskDialogProps) {
  if (!ask || !worker) {
    return null;
  }
  if (ask.kind === "revoke") {
    return (
      <Dialog
        title={`Revoke ${worker.name}?`}
        tone="danger"
        icon="alert"
        onClose={onClose}
        dismissible={!busy}
        note={
          <TextField
            label={`Type ${worker.name} to revoke it`}
            value={ask.typed}
            onChange={onTyped}
            mono
            placeholder={worker.name}
            autoComplete="off"
            error={ask.problem ?? undefined}
          />
        }
        actions={
          <>
            <Button variant="secondary" label="Keep it" onPress={onClose} />
            <Button variant="danger" label="Revoke worker" busy={busy} disabled={!revokeArmed(ask, worker)} onPress={onConfirm} />
          </>
        }
      >
        <Stack gap={2}>
          <Text>{revokeWarning(worker, running)}</Text>
          <Text tone="muted" size="sm">
            Revoke is only at the main's own console. The worker keeps its own store; its spool of results is not imported.
          </Text>
        </Stack>
      </Dialog>
    );
  }
  const problem = ask.problem ?? (ask.name === worker.name ? null : nameProblem(ask.name, taken));
  return (
    <Dialog
      title={`Rename ${worker.name}`}
      icon="edit"
      onClose={onClose}
      dismissible={!busy}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={onClose} />
          <Button label="Save name" busy={busy} disabled={ask.name.trim() === worker.name || nameProblem(ask.name, taken) !== null} onPress={onConfirm} />
        </>
      }
    >
      <TextField
          label="Worker name"
          value={ask.name}
          onChange={onName}
          mono
          autoComplete="off"
          maxLength={NAME_MAX}
          hint={`1 to ${NAME_MAX} characters. It names the worker here, in placement lines and in vth nodes.`}
          error={problem ?? undefined}
        />
    </Dialog>
  );
}

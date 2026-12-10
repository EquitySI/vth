import { Button, Dialog, Stack, Text, TextField } from "../../design/primitives";
import { endProblem, type DetailDialog } from "./model";

// The form of the detail: Refit, a job with an end date. Start paper and the switch dialog are not here.

export interface RefitDialogProps {
  dialog: Extract<DetailDialog, { kind: "refit" }>;
  dataset: { id: string; start: string; end: string };
  onWrite: (text: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function RefitDialog({ dialog, dataset, onWrite, onClose, onConfirm }: RefitDialogProps) {
  const problem = dialog.tried ? endProblem(dialog.end, dataset) : null;
  return (
    <Dialog
      title={`Refit ${dialog.ref}`}
      onClose={onClose}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={onClose} />
          <Button label="Refit" onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>The same candidates, sources, parameters, profile and settings, on today's engine, with data up to the day you give and no holdout.</Text>
        <TextField
          label="Data up to"
          value={dialog.end}
          onChange={onWrite}
          mono
          placeholder="YYYY-MM-DD"
          hint={`${dataset.id} has data from ${dataset.start} to ${dataset.end}.`}
          error={problem ?? undefined}
        />
        <Text size="sm" tone="muted">The fit opens in the builder's results. Saving it there makes the next version; no account changes by itself.</Text>
      </Stack>
    </Dialog>
  );
}

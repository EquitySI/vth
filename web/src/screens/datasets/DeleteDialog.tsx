import { useState } from "react";
import type { DatasetRow } from "../../design/contract/datasets";
import { Button, Dialog, Notice, Stack, Text } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { toErrorView } from "../shared/resource";
import { formatBytes } from "./format";

// "Delete" asks once, with what goes. The dataset stays in the list: a market as not downloaded, as the design has it.

export interface DeleteDialogProps {
  dataset: Pick<DatasetRow, "id" | "kind" | "rows" | "size_bytes">;
  /** Runs `data delete`; a refusal rejects and is shown verbatim. */
  onConfirm: () => Promise<unknown>;
  onClose: () => void;
}

export function DeleteDialog({ dataset, onConfirm, onClose }: DeleteDialogProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirm = () => {
    if (busy) {
      return undefined;
    }
    setBusy(true);
    setError(null);
    return onConfirm().then(onClose, (failure: unknown) => {
      setBusy(false);
      setError(toErrorView(failure).message);
    });
  };
  return (
    <Dialog
      title={`Delete the data of ${dataset.id}?`}
      tone="danger"
      icon="trash"
      onClose={onClose}
      dismissible={!busy}
      actions={
        <>
          <Button variant="secondary" label="Keep it" disabled={busy} onPress={onClose} />
          <Button variant="danger" icon="trash" label="Delete data" busy={busy} disabled={busy} onPress={confirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Text>{`${formatCount(dataset.rows)} rows (${formatBytes(dataset.size_bytes ?? 0)}) are removed from this PC.`}</Text>
        <Text>
          {dataset.kind === "market"
            ? "The dataset stays in the list as not downloaded. You can download it again."
            : dataset.kind === "sample"
              ? "The sample was generated on this PC. It cannot be downloaded."
              : "The dataset leaves the list. Its bars in the store stay."}
        </Text>
        {error ? (
          <Notice tone="danger" title="Not deleted">
            {error}
          </Notice>
        ) : null}
      </Stack>
    </Dialog>
  );
}

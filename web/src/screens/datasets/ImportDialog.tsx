import { useRef, useState } from "react";
import { Button, Dialog, Notice, Stack, Text, TextField } from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { idOfFile, importErrors, venueOf, type ImportDraft } from "./importForm";

// Import a file as a dataset. Source and Market are optional and go together: left empty, the dataset is listed with
// "Unknown venue".

export interface ImportDialogProps {
  /** Runs `data import`; a refusal rejects and is shown verbatim. */
  onImport: (file: File, id: string, venue: { source?: string; market?: string }) => Promise<unknown>;
  onClose: () => void;
}

export function ImportDialog({ onImport, onClose }: ImportDialogProps) {
  const [file, setFile] = useState<File | null>(null);
  const [draft, setDraft] = useState<ImportDraft>({ id: "", source: "", market: "" });
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const sent = useRef(false);
  const errors = importErrors(draft, file !== null);
  const edit = (change: Partial<ImportDraft>) => {
    setDraft((current) => ({ ...current, ...change }));
    setRefused(null);
  };
  const press = () => {
    setShown(true);
    if (sent.current || file === null || Object.keys(errors).length > 0) {
      return undefined;
    }
    sent.current = true;
    setBusy(true);
    return onImport(file, draft.id.trim(), venueOf(draft)).then(onClose, (failure: unknown) => {
      sent.current = false;
      setBusy(false);
      setRefused(toErrorView(failure).message);
    });
  };
  return (
    <Dialog
      title="Import a file"
      icon="upload"
      onClose={onClose}
      dismissible={!busy}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={busy} onPress={onClose} />
          <Button icon="upload" label="Import" busy={busy} onPress={press} />
        </>
      }
    >
      <Stack gap={3}>
        <Text>Add a Parquet or CSV file of bars to the datasets. It is checked before it is kept.</Text>
        <Stack gap={1}>
          <label>
            <Text size="sm" weight="medium">
              File
            </Text>
            <input
              type="file"
              accept=".parquet,.csv"
              aria-label="File"
              disabled={busy}
              onChange={(event) => {
                const picked = event.target.files?.[0] ?? null;
                setFile(picked);
                if (picked && draft.id === "") {
                  edit({ id: idOfFile(picked.name) });
                }
              }}
            />
          </label>
          {shown && errors.file ? (
            <Text size="sm" tone="danger">
              {errors.file}
            </Text>
          ) : null}
        </Stack>
        <TextField label="Dataset id" mono value={draft.id} error={shown ? errors.id : undefined} onChange={(id) => edit({ id })} />
        <Stack direction="row" gap={3}>
          <TextField label="Source" mono placeholder="binance" value={draft.source} onChange={(source) => edit({ source })} />
          <TextField label="Market" mono placeholder="spot-usdt" value={draft.market} onChange={(market) => edit({ market })} />
        </Stack>
        {shown && errors.venue ? (
          <Text size="sm" tone="danger">
            {errors.venue}
          </Text>
        ) : (
          <Text size="sm" tone="muted">
            Optional. Left empty, the dataset shows Unknown venue.
          </Text>
        )}
        {refused ? (
          <Notice tone="danger" title="Not imported">
            {refused}
          </Notice>
        ) : null}
      </Stack>
    </Dialog>
  );
}

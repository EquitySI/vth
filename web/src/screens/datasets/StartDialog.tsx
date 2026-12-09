import { useRef, useState } from "react";
import type { DatasetRow } from "../../design/contract/datasets";
import { Button, Dialog, Stack, Text, TextField } from "../../design/primitives";
import { toErrorView } from "../shared/resource";
import { defaultStart, startError } from "./start";

// Download asks for the start, then runs one `data download --id ID --start DAY` as a job: the row shows its progress.
// The button is busy from the first press and takes no second one.

export interface StartDialogProps {
  dataset: Pick<DatasetRow, "id" | "interval" | "listed" | "broker_name" | "type">;
  now: () => string;
  /** Starts the job; a refusal rejects and is shown verbatim. */
  onStart: (id: string, start: string) => Promise<unknown>;
  onClose: () => void;
}

export function StartDialog({ dataset, now, onStart, onClose }: StartDialogProps) {
  const [start, setStart] = useState(() => defaultStart(dataset.interval, now()));
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const sent = useRef(false);
  const invalid = startError(start, now());
  const press = () => {
    setTouched(true);
    if (sent.current || invalid !== null) {
      return undefined;
    }
    sent.current = true;
    setBusy(true);
    setRefused(null);
    return onStart(dataset.id, start.trim()).then(onClose, (failure: unknown) => {
      sent.current = false;
      setBusy(false);
      setRefused(toErrorView(failure).message);
    });
  };
  return (
    <Dialog
      title={`Download ${dataset.id}`}
      icon="download"
      onClose={onClose}
      dismissible={!busy}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={busy} onPress={onClose} />
          <Button icon="download" label="Download" busy={busy} onPress={press} />
        </>
      }
    >
      <Stack gap={3}>
        <Text>
          {dataset.listed.length > 0
            ? `The ${dataset.listed.length} symbols of the list are downloaded as a job, from this day to the latest closed bar.`
            : "The list of this market is made at the first download, from its broker's public market data. Then its symbols are downloaded as a job, from this day to the latest closed bar."}
        </Text>
        <TextField
          label="From"
          mono
          value={start}
          placeholder="YYYY-MM-DD"
          error={(touched || start !== defaultStart(dataset.interval, now())) && invalid ? invalid : refused ?? undefined}
          onChange={(value) => {
            setStart(value);
            setRefused(null);
          }}
        />
      </Stack>
    </Dialog>
  );
}

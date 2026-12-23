import { Button, Dialog, Notice, Select, Stack, Text, TextArea, TextField } from "../../design/primitives";
import { plural } from "../shared/format";
import { NAME_RULE, NEW_STRATEGY, type SaveAction, type SaveModel } from "./save";

export interface SaveDialogProps {
  save: SaveModel;
  /** The strategies that exist. */
  names: readonly string[];
  /** The fit run being saved. */
  run: string;
  dispatch: (action: SaveAction) => void;
  onConfirm: () => unknown;
}

export function SaveDialog({ save, names, run, dispatch, onConfirm }: SaveDialogProps) {
  const fresh = save.target === NEW_STRATEGY;
  const nameProblem = save.problems.find((problem) => problem.field === "name")?.message;
  const taken = fresh && names.includes(save.name.trim());
  const close = () => dispatch({ type: "close" });
  return (
    <Dialog
      title="Save as a strategy"
      onClose={close}
      dismissible={!save.saving}
      actions={
        <>
          <Button label="Cancel" variant="secondary" disabled={save.saving} onPress={close} />
          <Button label="Save" busy={save.saving} disabled={save.saving} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        {save.problems.length > 0 ? (
          <Notice tone="danger" title={`Not saved: ${plural(save.problems.length, "problem")}`}>
            <Stack gap={1}>
              {save.problems.map((problem) => (
                <Text key={problem.message}>{problem.message}</Text>
              ))}
            </Stack>
          </Notice>
        ) : null}
        {save.error ? (
          <Notice tone="danger" title="Not saved">
            {save.error.message}
          </Notice>
        ) : null}
        <Select
          label="Strategy"
          disabled={save.saving}
          value={save.target}
          options={[
            { value: NEW_STRATEGY, label: "A new strategy", detail: "Saved as version 1" },
            ...names.map((name) => ({ value: name, label: name, detail: "Saved as its next version", group: "Add a version to" })),
          ]}
          onChange={(target) => dispatch({ type: "target", target })}
        />
        {fresh ? (
          <TextField
            label="Name"
            value={save.name}
            mono
            maxLength={64}
            readOnly={save.saving}
            error={nameProblem}
            hint={taken ? `${save.name.trim()} exists: this saves its next version.` : NAME_RULE}
            onChange={(name) => dispatch({ type: "name", name })}
          />
        ) : null}
        <TextArea label="Note" value={save.note} rows={2} readOnly={save.saving} placeholder="What this version is, for the history" onChange={(note) => dispatch({ type: "note", note })} />
        <Text size="sm" tone="muted">{`Saves the fit ${run}. A saved version never changes, and no account takes it by itself.`}</Text>
      </Stack>
    </Dialog>
  );
}

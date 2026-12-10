import { Button, Dialog, Notice, Select, Skeleton, Stack, TextField } from "../../design/primitives";
import type { NewBotForm } from "./bots";

// The New bot dialog (PC, Spec 39 section 8.2): a name and what the bot does, each with a default, and the rest under
// More. No id is asked: it is made from the name.

export interface NewBotDialogProps {
  form: NewBotForm;
  onPick: (template: string) => void;
  onName: (value: string) => void;
  onDepartment: (value: string) => void;
  onHarness: (value: string) => void;
  onMoreChoices: () => void;
  onCreate: () => void;
  onClose: () => void;
}

export function NewBotDialog({ form, onPick, onName, onDepartment, onHarness, onMoreChoices, onCreate, onClose }: NewBotDialogProps) {
  const picked = form.templates?.find((template) => template.id === form.template);
  return (
    <Dialog
      title="New bot"
      icon="bot"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={onClose} />
          <Button label="Create bot" icon="plus" busy={form.sending} disabled={!picked || form.sending} onPress={onCreate} />
        </>
      }
    >
      <Stack gap={4}>
        {form.refusal ? (
          <Notice tone="danger" title="The bot was not created">
            {form.refusal}
          </Notice>
        ) : null}
        {form.templates === null ? (
          <Skeleton label="Loading the choices" rows={2} />
        ) : (
          <>
            <TextField label="Name" value={form.name} onChange={onName} placeholder={picked?.name} />
            <Select
              label="What it does"
              value={form.template ?? ""}
              onChange={onPick}
              options={form.templates.map((template) => ({ value: template.id, label: template.name, detail: template.description }))}
              hint={picked?.description}
            />
            <Stack align="start">
              <Button variant="link" label={form.more ? "Hide more" : "More"} icon={form.more ? "chevronUp" : "chevronDown"} pressed={form.more} onPress={onMoreChoices} />
            </Stack>
            {form.more ? (
              <Stack gap={3}>
                <Select
                  label="Department"
                  value={form.department ?? ""}
                  onChange={onDepartment}
                  options={[{ value: "", label: "None" }, ...form.departments.map((department) => ({ value: department.id, label: department.name }))]}
                />
                <Select
                  label="Answers with"
                  value={form.harness ?? ""}
                  onChange={onHarness}
                  options={[
                    { value: "", label: "The default" },
                    ...form.harnesses.map((harness) => ({ value: harness.name, label: harness.name, disabled: !harness.ready, detail: harness.ready ? undefined : "not ready" })),
                  ]}
                />
              </Stack>
            ) : null}
          </>
        )}
      </Stack>
    </Dialog>
  );
}

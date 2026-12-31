import type { ScreenState } from "../../design/contract/common";
import type { AgentTemplate, TemplatesView } from "../../design/contract/agentTemplates";
import type { ProviderInfo } from "../../design/contract/providers";
import { AgentCard, AvatarPicker, Button, Dialog, Kbd, Notice, ProviderSelect, Segmented, Skeleton, Stack, Text, TextArea, TextField, type AvatarValue } from "../../design/primitives";
import { PluginNeeded } from "../chat/PluginNeeded";
import type { MissingHarness } from "../chat/providers";
import { skillWords } from "./agentsData";
import { NAME_MAX, nameProblem, type CreateForm } from "./agents";

// The New agent dialog (UX11-34, design agent-create): the first step is "From a template | Blank" (a short list with a
// search), the second the simple form: the avatar with a pencil (marks, backgrounds or a picture cropped here), a large
// Name, "What it does" and the Harness. No id is asked: `bots create` makes it from the name. A name another agent has is
// said before anything is sent. Ctrl+Enter creates.

export interface NewAgentHandlers {
  onSource: (value: "template" | "blank") => void;
  onQuery: (value: string) => void;
  onTemplate: (template: AgentTemplate) => void;
  onBlank: () => void;
  onBack: () => void;
  onName: (value: string) => void;
  onDescription: (value: string) => void;
  onHarness: (value: string | null) => void;
  onAvatar: (value: AvatarValue) => void;
  onCreate: () => void;
  onClose: () => void;
}

export interface NewAgentDialogProps {
  form: CreateForm;
  templates: ScreenState<TemplatesView>;
  /** The harnesses of this PC with their state: only a ready one can be picked. */
  providers: readonly ProviderInfo[];
  /** The harness of the form when nothing on this PC serves it: the dialog says which plugin it needs. */
  missing?: MissingHarness | null | undefined;
  /** Go to an address of this app (the review of that plugin). */
  onNavigate?: ((address: string) => void) | undefined;
  /** The names that are taken. */
  taken: readonly string[];
  handlers: NewAgentHandlers;
}

/** The most roles the list shows; a search narrows it. */
const SHOWN = 6;

function TemplateStep({ form, templates, handlers }: Pick<NewAgentDialogProps, "form" | "templates" | "handlers">) {
  const all = (templates.data?.items ?? []).filter((entry) => entry.available);
  const words = form.query.trim().toLowerCase();
  const found = words === "" ? all : all.filter((entry) => [entry.name, entry.job, entry.department].some((text) => text.toLowerCase().includes(words)));
  const shown = found.slice(0, SHOWN);
  return (
    <Stack gap={3}>
      <Segmented
        label="Start from"
        value={form.source}
        options={[
          { value: "template", label: "From a template" },
          { value: "blank", label: "Blank" },
        ]}
        onChange={(value) => handlers.onSource(value === "blank" ? "blank" : "template")}
      />
      {form.source === "blank" ? (
        <Text tone="muted">Start from nothing. You choose the name, the mark and the harness, and say what it does.</Text>
      ) : templates.status === "loading" ? (
        <Skeleton label="Loading the templates" rows={4} slow={templates.slow} />
      ) : templates.data === null ? (
        <Notice tone="danger" title="The templates did not load">
          {`${templates.error?.message ?? "The PC did not answer."} You can still start with a blank agent.`}
        </Notice>
      ) : (
        <Stack gap={2}>
          <TextField label="Search roles" compact icon="search" value={form.query} onChange={handlers.onQuery} placeholder="Search role, job or department" />
          <Stack gap={1}>
            {shown.map((entry) => (
              <AgentCard
                key={entry.id}
                look="row"
                mode="radio"
                name={entry.name}
                job={entry.job}
                department={entry.department}
                art={entry.avatar}
                harness={entry.harness}
                harnessName={entry.harness_name}
                model={entry.model}
                skills={skillWords(entry.skills)}
                head={entry.head}
                selected={form.template === entry.id}
                onSelect={() => handlers.onTemplate(entry)}
              />
            ))}
          </Stack>
          {found.length === 0 ? <Text tone="muted">No role matches. Try another word, or start with a blank agent.</Text> : null}
          {found.length > shown.length ? <Text size="sm" tone="muted">{`${found.length - shown.length} more. Search to narrow the list.`}</Text> : null}
        </Stack>
      )}
    </Stack>
  );
}

export function NewAgentDialog({ form, templates, providers, missing, onNavigate, taken, handlers }: NewAgentDialogProps) {
  const creating = form.phase === "creating";
  if (form.step === "template") {
    return (
      <Dialog
        title="New agent"
        icon="bot"
        onClose={handlers.onClose}
        actions={
          <>
            <Button variant="ghost" label="Cancel" onPress={handlers.onClose} />
            {form.source === "blank" ? <Button label="Continue" onPress={handlers.onBlank} /> : null}
          </>
        }
      >
        <TemplateStep form={form} templates={templates} handlers={handlers} />
      </Dialog>
    );
  }
  const problem = nameProblem(form.name, taken);
  // A taken name is said as it is typed; an empty one only once Create was tried.
  const shown = form.tried || form.refusal !== null || (problem !== null && form.name.trim() !== "") ? problem : null;
  const create = () => {
    if (!creating) {
      handlers.onCreate();
    }
  };
  return (
    <Dialog
      title="New agent"
      icon="bot"
      onClose={handlers.onClose}
      dismissible={!creating}
      onCommit={create}
      note={
        <Text size="sm" tone="muted">
          <Kbd keys={["Ctrl", "Enter"]} /> creates the agent.
        </Text>
      }
      actions={
        <>
          <Button variant="ghost" label="Back" onPress={handlers.onBack} disabled={creating} />
          <Button variant="ghost" label="Cancel" onPress={handlers.onClose} disabled={creating} />
          <Button label={form.phase === "failed" ? "Try again" : "Create"} icon={form.phase === "failed" ? "refresh" : "plus"} busy={creating} onPress={create} />
        </>
      }
    >
      <Stack gap={4}>
        {form.phase === "failed" ? (
          <Notice tone="danger" title="The agent was not created">
            {form.refusal ?? "The PC did not answer."}
          </Notice>
        ) : null}
        <Stack direction="row" gap={4} align="start" wrap>
          <AvatarPicker name={form.name} value={{ art: form.art, picture: form.picture }} onChange={handlers.onAvatar} size={56} disabled={creating} />
          <Stack gap={1}>
            <TextField label="Name" large value={form.name} onChange={handlers.onName} placeholder="Name the agent" {...(shown ? { error: shown } : {})} disabled={creating} maxLength={NAME_MAX} />
          </Stack>
        </Stack>
        <TextArea label="What it does" rows={2} value={form.description} onChange={handlers.onDescription} placeholder="Who it is and what it does" disabled={creating} />
        <ProviderSelect
          label="Harness"
          value={form.harness}
          providers={providers}
          defaultLabel="Chat default"
          disabled={creating}
          onChange={handlers.onHarness}
        />
        {missing && onNavigate ? <PluginNeeded needs="This agent" missing={missing} onNavigate={onNavigate} note="You can also pick another harness." /> : null}
      </Stack>
    </Dialog>
  );
}

import type { ChatBotChoice, HarnessChoice } from "../../design/contract/chat";
import { Button, Dialog, Notice, Select, Skeleton, Stack, Text, TextField } from "../../design/primitives";
import { plural } from "../shared/format";
import { TITLE_LIMIT, titleProblem, type ChatDialog, type DeleteForm, type NewChatForm, type RenameForm, type RenewForm } from "./chat";
import type { ChatHarness } from "./client";
import { PluginNeeded } from "./PluginNeeded";

// The questions of Chat: New chat (an agent, or a plain chat with a harness), Rename, Delete and Renew Home. A refusal
// of the command shows in the dialog, word for word.

export interface ChatDialogHandlers {
  onBot: (bot: string) => void;
  onHarness: (harness: string) => void;
  onTitle: (title: string) => void;
  /** Start, Save or Delete: the dialog's main action. */
  onConfirm: () => void;
  onClose: () => void;
}

function Refusal({ title, message }: { title: string; message: string | null }) {
  return message ? (
    <Notice tone="danger" title={title}>
      {message}
    </Notice>
  ) : null;
}

/** The plugin a refusal is about: the PC refuses a chat whose harness nothing serves with the words of that harness's row. */
const neededBy = (refusal: string | null, harnesses: readonly HarnessChoice[] | null) =>
  refusal === null ? null : ((harnesses ?? []).map((entry) => (entry as ChatHarness).missing).find((missing) => missing?.hint === refusal) ?? null);

function NewChat({ form, bots, handlers, onNavigate }: { form: NewChatForm; bots: readonly ChatBotChoice[]; handlers: ChatDialogHandlers; onNavigate: (address: string) => void }) {
  const plain = form.bot === "";
  const missing = neededBy(form.refusal, form.harnesses);
  const none = plain && form.harnesses !== null && !form.harnesses.some((harness) => harness.ready);
  const waiting = plain && (form.harnesses === null || form.harness === "");
  return (
    <Dialog
      title="New chat"
      icon="plus"
      onClose={handlers.onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={handlers.onClose} />
          <Button label="Start chat" busy={form.sending} disabled={form.sending || waiting} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Stack gap={4}>
        {missing ? <PluginNeeded needs="This chat" missing={missing} onNavigate={onNavigate} /> : <Refusal title="The chat was not started" message={form.refusal} />}
        <Select
          label="Agent"
          value={form.bot}
          onChange={handlers.onBot}
          options={[
            { value: "", label: "No agent (plain chat)" },
            ...bots.map((bot) => ({ value: bot.id, label: bot.name, disabled: !bot.enabled, detail: bot.enabled ? undefined : "off" })),
          ]}
          hint="An agent that is off cannot be chatted with."
        />
        {plain ? (
          form.harnesses === null ? (
            <Skeleton label="Loading the harnesses" rows={1} />
          ) : (
            <Select
              label="Harness"
              value={form.harness}
              onChange={handlers.onHarness}
              options={form.harnesses.map((harness) => ({
                value: harness.name,
                label: harness.display_name,
                disabled: !harness.ready,
                detail: harness.ready ? undefined : (harness.reason ?? "not ready"),
              }))}
              hint={none ? "No harness is ready on this computer." : undefined}
            />
          )
        ) : (
          <Text size="sm" tone="muted">
            The agent answers with its own harness and model.
          </Text>
        )}
      </Stack>
    </Dialog>
  );
}

function Rename({ form, handlers }: { form: RenameForm; handlers: ChatDialogHandlers }) {
  const problem = titleProblem(form.title);
  return (
    <Dialog
      title="Rename chat"
      icon="edit"
      onClose={handlers.onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={handlers.onClose} />
          <Button label="Save" busy={form.sending} disabled={form.sending || problem !== null || form.title.trim() === form.current} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Stack gap={4}>
        <Refusal title="The chat was not renamed" message={form.refusal} />
        <TextField label="Title" value={form.title} onChange={handlers.onTitle} maxLength={TITLE_LIMIT + 20} hint={`1 to ${TITLE_LIMIT} characters.`} error={problem ?? undefined} />
      </Stack>
    </Dialog>
  );
}

function Delete({ form, handlers }: { form: DeleteForm; handlers: ChatDialogHandlers }) {
  return (
    <Dialog
      title="Delete this chat?"
      icon="trash"
      tone="danger"
      onClose={handlers.onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={handlers.onClose} />
          <Button variant="danger" icon="trash" label="Delete chat" busy={form.sending} disabled={form.sending} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Refusal title="The chat was not deleted" message={form.refusal} />
        <Text weight="medium">{form.title}</Text>
        <Text>{form.messages === 0 ? "This removes the chat from this PC. It cannot be undone." : `This removes the chat and its ${plural(form.messages, "message")} from this PC. It cannot be undone.`}</Text>
      </Stack>
    </Dialog>
  );
}

function Renew({ form, handlers }: { form: RenewForm; handlers: ChatDialogHandlers }) {
  return (
    <Dialog
      title={`Renew ${form.name}'s Home?`}
      icon="refresh"
      onClose={handlers.onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={handlers.onClose} />
          <Button icon="refresh" label="Renew Home" busy={form.sending} disabled={form.sending} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Refusal title="Home was not renewed" message={form.refusal} />
        <Text>{`Home starts again with no messages. The Home it replaces is kept in All chats; ${form.name} does not see it any more.`}</Text>
      </Stack>
    </Dialog>
  );
}

export function ChatDialogs({ dialog, bots, handlers, onNavigate }: { dialog: ChatDialog | null; bots: readonly ChatBotChoice[]; handlers: ChatDialogHandlers; onNavigate: (address: string) => void }) {
  if (!dialog) {
    return null;
  }
  switch (dialog.kind) {
    case "new":
      return <NewChat form={dialog} bots={bots} handlers={handlers} onNavigate={onNavigate} />;
    case "rename":
      return <Rename form={dialog} handlers={handlers} />;
    case "delete":
      return <Delete form={dialog} handlers={handlers} />;
    case "renew":
      return <Renew form={dialog} handlers={handlers} />;
  }
}

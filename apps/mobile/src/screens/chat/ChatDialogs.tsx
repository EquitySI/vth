import { useT } from "../../design/i18n";
import { Button, Dialog, Notice, Stack, Text, TextField } from "../../design/primitives";
import { plural } from "../shared/format";
import { TITLE_LIMIT, titleProblem, type ChatDialog, type DeleteForm, type RenameForm, type RenewForm } from "./chat";

// The questions of an open chat: Rename, Delete and, for Home, Renew. A refusal of the command shows in the dialog, word for
// word.

export interface ChatDialogHandlers {
  onTitle: (title: string) => void;
  /** Save, Delete chat or Renew Home: the dialog's main action. */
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

function Rename({ form, handlers }: { form: RenameForm; handlers: ChatDialogHandlers }) {
  const t = useT();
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
        <TextField label={t("Title")} value={form.title} onChange={handlers.onTitle} maxLength={TITLE_LIMIT + 20} hint={`1 to ${TITLE_LIMIT} characters.`} error={problem ?? undefined} />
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
        <Text>{form.messages === 0 ? "This removes the chat from the computer. It cannot be undone." : `This removes the chat and its ${plural(form.messages, "message")} from the computer. It cannot be undone.`}</Text>
      </Stack>
    </Dialog>
  );
}

function Renew({ form, handlers }: { form: RenewForm; handlers: ChatDialogHandlers }) {
  const { name } = form.agent;
  return (
    <Dialog
      title={`Renew the Home session of ${name}?`}
      icon="refresh"
      onClose={handlers.onClose}
      dismissible={!form.sending}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={form.sending} onPress={handlers.onClose} />
          <Button icon="refresh" label={form.refusal === null ? "Renew Home" : "Try again"} busy={form.sending} disabled={form.sending} onPress={handlers.onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        {form.unconfirmed ? (
          <Notice tone="warning" title="The computer did not confirm the new Home">
            It may have started. Look in Chats before you try again.
          </Notice>
        ) : (
          <Refusal title="Home was not renewed" message={form.refusal} />
        )}
        <Text>{`The old Home is kept as "Home until …". The new Home is empty, and ${name} starts it fresh.`}</Text>
        <Text tone="muted">A Home session is never deleted or renamed, only renewed.</Text>
      </Stack>
    </Dialog>
  );
}

export function ChatDialogs({ dialog, handlers }: { dialog: ChatDialog | null; handlers: ChatDialogHandlers }) {
  switch (dialog?.kind) {
    case undefined:
      return null;
    case "rename":
      return <Rename form={dialog} handlers={handlers} />;
    case "delete":
      return <Delete form={dialog} handlers={handlers} />;
    case "renew":
      return <Renew form={dialog} handlers={handlers} />;
  }
}

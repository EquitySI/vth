import type { ErrorView } from "../../design/contract/common";
import type { AccountStatus, Environment } from "../../design/contract/connectors";
import { Button, Dialog, Notice, Stack, Text } from "../../design/primitives";
import { ModeBadge } from "../../screens/connectors/badges";
import type { HaltModel } from "./haltModel";

// The Halt sheet of the phone's Home: a bottom sheet on a phone, a centred dialog on a tablet (the Dialog
// primitive does both). Its words are Account detail's confirm, so the two agree: halting is allowed on
// every platform (D-111), resuming stays on the PC.

export const HALT_WORDS = {
  stops: "New orders stop until someone resumes it on the PC.",
  open: "Orders already open stay on the book. Cancelling them at the PC still works.",
  live: "This is a live account: real money.",
  sandbox: "This is a sandbox account: test money.",
} as const;

/** The server's message and its problems, each as a sentence, verbatim. */
export function errorText(error: ErrorView): string {
  const sentence = (text: string) => (/[.!?:]$/.test(text) ? text : `${text}.`);
  return [error.message, ...error.problems.map((problem) => problem.message)].map(sentence).join(" ");
}

/** What the sheet needs of the account to say its mode: unknown until the PC has told it. */
export interface HaltedAccount {
  environment: Environment;
  status: AccountStatus;
}

export interface HaltSheetViewProps {
  model: HaltModel;
  /** The account the sheet is about, when its mode is known. */
  account: HaltedAccount | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function HaltSheetView({ model, account, onCancel, onConfirm }: HaltSheetViewProps) {
  const key = model.key ?? "";
  const sending = model.phase === "sending";
  return (
    <Dialog
      title={`Halt ${key}?`}
      icon="halt"
      tone="danger"
      dismissible={!sending}
      onClose={onCancel}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={sending} onPress={onCancel} />
          <Button variant="danger" icon="halt" label={sending ? "Halting..." : `Halt ${key}`} busy={sending} disabled={sending} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        {model.phase === "failed" && model.error ? (
          <Notice
            tone="danger"
            title={`${key} was not halted`}
            action={model.error.retryable ? { label: "Try again", onPress: onConfirm } : undefined}
          >
            {`${errorText(model.error)} ${account && account.status !== "live" ? "It is not halted." : "It may still be trading."}${
              model.error.retryable ? " If it keeps failing, halt it at the PC." : " Halt it at the PC."
            }`}
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" weight="medium">{key}</Text>
          {account ? <ModeBadge environment={account.environment} /> : null}
        </Stack>
        <Text>{HALT_WORDS.stops}</Text>
        <Text tone="muted" size="sm">
          {account ? `${HALT_WORDS.open} ${account.environment === "SANDBOX" ? HALT_WORDS.sandbox : HALT_WORDS.live}` : HALT_WORDS.open}
        </Text>
      </Stack>
    </Dialog>
  );
}

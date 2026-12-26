import type { ErrorView } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import { Button, Dialog, Notice, Stack, Text } from "../../design/primitives";
import { ModeBadge } from "../connectors/badges";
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

/** The failures that leave open whether the PC halted: the request may have reached it and only the answer was lost. */
const OPEN_FAILURES: ReadonlySet<string> = new Set(["NETWORK", "TIMEOUT", "ABORTED", "SERVER", "BAD_RESPONSE", "HALT_NOT_CONFIRMED"]);

/** What a failed halt is called. The app never sends it again by itself: the person decides. */
export const haltFailedTitle = (key: string, code: string): string => (OPEN_FAILURES.has(code) ? `The halt of ${key} is not confirmed` : `${key} was not halted`);

export interface HaltSheetProps {
  model: HaltModel;
  /** The account the sheet is about, as the card lists it. */
  account: LiveAccount | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function HaltSheet({ model, account, onCancel, onConfirm }: HaltSheetProps) {
  const key = model.key ?? account?.key ?? "";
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
            title={haltFailedTitle(key, model.error.code)}
            action={{ label: "Try again", onPress: onConfirm }}
          >
            {`${errorText(model.error)} The PC did not confirm the halt, so it may still be trading. If it keeps failing, halt it at the PC.`}
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" weight="medium">{key}</Text>
          {account ? <ModeBadge environment={account.environment} /> : null}
        </Stack>
        <Text>{HALT_WORDS.stops}</Text>
        <Text tone="muted" size="sm">
          {`${HALT_WORDS.open} ${account?.environment === "SANDBOX" ? HALT_WORDS.sandbox : HALT_WORDS.live}`}
        </Text>
      </Stack>
    </Dialog>
  );
}

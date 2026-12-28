import { useRef, useState } from "react";
import { removeApi } from "../../api/connectors";
import type { ErrorView } from "../../design/contract/common";
import type { AccountUnavailable } from "../../design/contract/connectors";
import { Button, Dialog, Notice, Stack, Text } from "../../design/primitives";
import { toErrorView } from "../shared/resource";

// An account whose connector plugin was removed: why no connector serves it, and the way out, `connectors remove KEY`,
// which is asked first. It cannot sign in or trade, so the page offers neither; installing the plugin again brings it back.

/** The reason in the PC's words, as a sentence, and what brings the account back. */
export function unavailableText({ reason, plugin }: AccountUnavailable): string {
  return `${/[.!?]$/.test(reason) ? reason : `${reason}.`} Install ${plugin} to use the account again, or remove the account.`;
}

export interface RemoveAccountProps {
  account: string;
  onRemoved: () => void;
  onClose: () => void;
  /** The call that removes; the app's own unless a test gives another. */
  remove?: ((key: string) => Promise<void>) | undefined;
}

export function RemoveAccount({ account, onRemoved, onClose, remove = removeApi.remove }: RemoveAccountProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ErrorView | null>(null);
  // A second press lands in the same render: it still sends once.
  const sending = useRef(false);
  const send = () => {
    if (sending.current) {
      return;
    }
    sending.current = true;
    setBusy(true);
    setError(null);
    remove(account).then(onRemoved, (failure: unknown) => {
      sending.current = false;
      setBusy(false);
      setError(toErrorView(failure));
    });
  };
  return (
    <Dialog
      title={`Remove ${account}?`}
      icon="trash"
      tone="danger"
      dismissible={!busy}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Cancel" disabled={busy} onPress={onClose} />
          <Button variant="danger" icon="trash" label={busy ? "Removing..." : "Remove account"} busy={busy} disabled={busy} onPress={send} />
        </>
      }
    >
      <Stack gap={3}>
        {error ? (
          <Notice tone="danger" title={`${account} was not removed`}>
            {error.message}
          </Notice>
        ) : null}
        <Text>The account and its stored credentials are deleted from this PC. Its order records stay, and nothing is sent to the venue.</Text>
        <Text tone="muted" size="sm">To use it again, install its connector and add the account again.</Text>
      </Stack>
    </Dialog>
  );
}

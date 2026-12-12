import { Notice } from "../../design/primitives";

// The red notice of a reply that failed, for the Chat page and the Bot Dock: the reason, and Send again when there is a message to send.

export interface FailedReplyNoticeProps {
  /** The sentence the server stored, or the error of the turn this window streamed. */
  reason: string;
  /** Sends the message of the failed turn again; without it the notice has no button. */
  onSendAgain?: (() => void) | undefined;
}

export function FailedReplyNotice({ reason, onSendAgain }: FailedReplyNoticeProps) {
  return (
    <Notice tone="danger" title="The reply failed" action={onSendAgain ? { label: "Send again", onPress: onSendAgain } : undefined}>
      {reason}
    </Notice>
  );
}

import { Notice } from "../../design/primitives";

/** A chat that was added to this agent while its page was open. */
export interface BotChange {
  name: string;
  title: string;
  at: string;
}

/** The last two chats that were added to the agent while its page was open. */
export function NewChats({ changes }: { changes: readonly BotChange[] }) {
  return changes.slice(-2).map((change) => (
    <Notice key={change.at} tone="info" title={`${change.name} has a new chat`}>
      {`${change.title}. Its chats are updated below.`}
    </Notice>
  ));
}

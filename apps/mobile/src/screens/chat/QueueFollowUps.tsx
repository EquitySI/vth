import { QueueList } from "../../design/primitives";
import { goingOut, type LiveChat, type LiveState } from "./openChats";

/** The follow-ups that wait, above the message box: Edit, Remove and Send now on each, Resume while the list is paused. The
 * one that is going out is in the transcript already. */
export function QueueFollowUps({ state, chat }: { state: LiveState; chat: Pick<LiveChat, "edit" | "remove" | "sendNow" | "resume"> }) {
  const going = goingOut(state);
  return (
    <QueueList
      items={state.follow.queue.filter((entry) => entry !== going)}
      paused={state.follow.hold !== null}
      onEdit={chat.edit}
      onRemove={chat.remove}
      onSendNow={chat.sendNow}
      onResume={chat.resume}
    />
  );
}

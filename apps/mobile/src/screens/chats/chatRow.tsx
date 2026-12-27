import type { ChatEntry } from "../../design/contract/chatList";
import { own } from "../../design/i18n";
import { NeedsBell, Parts, RowMark, WorkMark, type GroupRow } from "../../design/primitives";
import { shortAgo, titleText } from "../chat/format";
import { WORK_WORD, lineOf, whoOf } from "./chats";

/** One chat as a row: its mark, title and time, one plain line, who answers and where, and a bell when it waits for the
 * person. The Chats list and the Feed draw it the same. A chat whose state is not known has a plain mark and no line. */
export function chatRow(chat: ChatEntry, now: Date, { computer, current, onOpen }: { computer: boolean; current?: string | undefined; onOpen: (chat: ChatEntry) => void }): GroupRow {
  const line = lineOf(chat);
  const who = <Parts items={[whoOf(chat), computer ? own(chat.computer.name) : null]} />;
  return {
    id: chat.id,
    lead: chat.state === null ? <RowMark icon="message" tone="muted" /> : <WorkMark state={chat.state} label={WORK_WORD[chat.state]} />,
    title: titleText(chat.title),
    second: line ?? who,
    meta: line === null ? undefined : who,
    time: shortAgo(chat.updated_at, now),
    mark: chat.state === "waiting" ? <NeedsBell /> : null,
    current: chat.id === current,
    onPress: () => onOpen(chat),
  };
}

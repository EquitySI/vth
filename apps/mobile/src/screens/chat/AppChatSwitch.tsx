import { useEffect, useState } from "react";
import type { ChatSession as SessionInfo } from "../../api/types";
import type { ChatBotChoice } from "../../design/contract/chat";
import { own } from "../../design/i18n";
import { BottomSheet, Button, GroupList, Section, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { toErrorView } from "../shared/resource";
import { NO_SEARCH, searchWanted, type ChatSearch } from "./chat";
import type { ChatClient } from "./client";
import { shortAgo, titleText } from "./format";
import { chatSwitch } from "./pickers";

// The sheet that switches the chat, opened from the header: the chats by agent, a search through the titles and the messages,
// and New chat at its foot.

export interface AppChatSwitchProps {
  client: Pick<ChatClient, "search">;
  sessions: readonly SessionInfo[];
  agents: readonly ChatBotChoice[];
  /** The open chat, and who answers it. */
  current: string;
  author: string;
  onOpen: (id: string) => void;
  onNew: () => void;
  onClose: () => void;
}

/** A pause in typing before the computer is asked. */
const TYPING_MS = 300;

export function AppChatSwitch({ client, sessions, agents, current, author, onOpen, onNew, onClose }: AppChatSwitchProps) {
  const now = useNow();
  const [search, setSearch] = useState(NO_SEARCH);
  const words = search.query.trim();
  useEffect(() => {
    if (!searchWanted(words)) {
      return undefined;
    }
    const controller = new AbortController();
    const tell = (found: ChatSearch["found"]) => !controller.signal.aborted && setSearch((before) => ({ ...before, found }));
    const timer = setTimeout(() => {
      client.search(words, controller.signal).then(
        (hits) => tell({ query: words, hits }),
        (error: unknown) => tell({ query: words, error: toErrorView(error).message }),
      );
    }, TYPING_MS);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [client, words]);

  const { groups, note, empty } = chatSwitch(search, sessions, agents);
  const pick = (id: string) => {
    if (id !== current) {
      onOpen(id);
    }
    onClose();
  };
  return (
    <BottomSheet
      title="Chats"
      subtitle={own(author)}
      onClose={onClose}
      search={{ label: "Search chats", value: search.query, onChange: (query) => setSearch((before) => ({ ...before, query })) }}
      footer={<Button variant="primary" fill icon="plus" label="New chat" onPress={onNew} />}
    >
      {note ? (
        <Text size="sm" tone="muted" announce>
          {note}
        </Text>
      ) : null}
      {empty ? (
        <Text tone="muted" announce>
          {empty}
        </Text>
      ) : null}
      {groups.map((group) => (
        <Section key={group.label} label={group.label} count={group.rows.length}>
          <GroupList
            label={group.label}
            rows={group.rows.map(({ id, title, second, session }) => ({
              id,
              title: titleText(title),
              second,
              meta: session?.home && title !== "Home" ? "Home" : session?.schedule_id ? "Scheduled" : undefined,
              time: session ? shortAgo(session.updated_at, now) : undefined,
              checked: id === current,
              onPress: () => pick(id),
            }))}
          />
        </Section>
      ))}
    </BottomSheet>
  );
}

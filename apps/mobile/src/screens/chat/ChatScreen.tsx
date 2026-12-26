import { useMemo, useState } from "react";
import { createChatReads } from "../../api/bots";
import { createChatsApi } from "../../api/chats";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import type { ChatApi } from "../../design/contract/chat";
import { useOpenAddress } from "../app-shell/AppShell";
import { Chats } from "../chats/Chats";
import { CHAT_SHOWS } from "../chats/chats";
import { BesideList, useBeside } from "../shared/BesideList";
import { nowIso, unpaired } from "../shared/refresh";
import { Chat, type ChatProps } from "./Chat";
import { EMPTY_NEW_CHAT, NewChat, type NewChatProps } from "./NewChat";
import { NotStarted, isNewChat, newChatAddress, startChat, type ChatAddress } from "./newChat";
import { streamSend } from "./send";
import type { ChatMemory, Reply } from "./chat";

// Chats over the paired computer: the list alone on a phone, and beside the open chat on a tablet in landscape. The address
// says what is open: `?session=` a conversation, `?new=1` a new one, with `draft` or `agent` from the page that asked, and
// `?show=waiting` the list with that filter.

/** The chat's reads and its stream over one transport. Nothing here reads in the background: another client's changes are not
 * listened to (Spec 30 section 6.8), so `subscribe` has nothing to subscribe to. */
export function chatApiOf(transport: Transport | null): ChatApi {
  if (!transport) {
    return { view: unpaired, search: unpaired, harnesses: unpaired, newSession: unpaired, rename: unpaired, remove: unpaired, send: unpaired, subscribe: () => () => undefined };
  }
  return { ...createChatReads(transport), send: streamSend(transport), subscribe: () => () => undefined };
}

/** What outlives a screen of the chats, for one computer: what is typed in each chat and in a new one, and the replies on
 * their way. */
interface Kept {
  computer: string;
  chats: NonNullable<ChatProps["memory"]>;
  fresh: NewChatProps["memory"];
  replies: Map<string, Reply>;
}

function keepFor(computer: string): Kept {
  let chats: ChatMemory | undefined;
  let fresh = EMPTY_NEW_CHAT;
  return {
    computer,
    chats: { read: () => chats, write: (value) => void (chats = value) },
    fresh: { read: () => fresh, write: (part) => void (fresh = { ...fresh, ...part }) },
    replies: new Map(),
  };
}

let last: Kept | null = null;

/** The one of this computer; what was kept for another is dropped. */
function keptFor(computer: string): Kept {
  if (last?.computer !== computer) {
    last = keepFor(computer);
  }
  return last;
}

export function ChatScreen({ address }: { address: ChatAddress }) {
  const { pairing } = useConnection();
  const computer = pairing?.deviceId ?? "";
  return <ChatPlace key={computer} computer={computer} address={address} />;
}

function ChatPlace({ computer, address }: { computer: string; address: ChatAddress }) {
  const { transport } = useConnection();
  const navigate = useOpenAddress();
  const beside = useBeside();
  const [mine] = useState(() => keptFor(computer));
  const [changes, setChanges] = useState(0);
  const changed = () => setChanges((count) => count + 1);

  const api = useMemo(() => chatApiOf(transport), [transport]);
  const reads = useMemo(() => (transport ? createChatsApi(transport) : { agents: unpaired, harnesses: unpaired, models: unpaired }), [transport]);
  const onBack = beside ? undefined : () => navigate("/chat");

  const open = address.session ? (
    <Chat key={address.session} api={api} now={nowIso} navigate={navigate} selected={address.session} replies={mine.replies} memory={mine.chats} onBack={onBack} onChanged={changed} />
  ) : isNewChat(address) ? (
    <NewChat
      key={`${address.agent ?? ""} ${address.draft ?? ""}`}
      api={reads}
      start={async (text, options) => {
        if (!transport) {
          throw new NotStarted("Not paired with a PC.", false);
        }
        const reply = await startChat(transport, text, options);
        mine.replies.set(reply.session, reply);
        changed();
        return reply;
      }}
      memory={mine.fresh}
      agent={address.agent}
      draft={address.draft}
      onBack={onBack}
      onAgents={() => navigate("/agents")}
      onStarted={(session) => navigate(`/chat?session=${encodeURIComponent(session)}`)}
    />
  ) : undefined;
  return (
    <BesideList
      list={
        <Chats
          key={address.show}
          current={address.session}
          show={CHAT_SHOWS.find((show) => show === address.show)}
          changes={changes}
          onOpen={(chat) => navigate(`/chat?session=${encodeURIComponent(chat.id)}`)}
          onNew={() => navigate(newChatAddress())}
        />
      }
      detail={open}
      hint={{ icon: "message", title: "Choose a chat", text: "It opens here, beside the list." }}
    />
  );
}

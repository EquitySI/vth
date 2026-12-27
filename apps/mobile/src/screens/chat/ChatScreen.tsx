import { useEffect, useMemo, useState } from "react";
import { BackHandler } from "react-native";
import { createChatsApi } from "../../api/chats";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import { useOpenAddress } from "../app-shell/AppShell";
import { useComputers } from "../app-shell/computers";
import { Chats } from "../chats/Chats";
import { CHAT_SHOWS } from "../chats/chats";
import { BesideList, useBeside } from "../shared/BesideList";
import { NoKey } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { unpaired } from "../shared/refresh";
import { Chat } from "./Chat";
import { EMPTY_NEW_CHAT, NewChat, type NewChatProps } from "./NewChat";
import { createChatClient } from "./client";
import { isNewChat, newChatAddress, startChat, type ChatAddress } from "./newChat";
import { createDesk, type Desk } from "./openChats";
import { useChatEntry } from "./useChatEntry";

// Chats over the paired computer: the list alone on a phone, and beside the open chat on a tablet in landscape. The address
// says what is open: `?session=` a conversation, `?new=1` a new one, with `draft` or `agent` from the page that asked, and
// `?show=waiting` the list with that filter.

/** What outlives a screen of the chats, for one computer: the chats this device writes in, and what is written in a new one. */
interface Kept {
  computer: string;
  desk: Desk;
  fresh: NewChatProps["memory"];
}

function keepFor(computer: string, transport: Transport | null): Kept {
  let fresh = EMPTY_NEW_CHAT;
  return {
    computer,
    desk: createDesk(transport),
    fresh: { read: () => fresh, write: (part) => void (fresh = { ...fresh, ...part }) },
  };
}

let last: Kept | null = null;

/** The one of this computer; what was kept for another is dropped, and nothing of it is sent any more. */
function keptFor(computer: string, transport: Transport | null): Kept {
  if (last?.computer !== computer) {
    last?.desk.close();
    last = keepFor(computer, transport);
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
  const [mine] = useState(() => keptFor(computer, transport));
  const [changes, setChanges] = useState(0);
  const changed = () => setChanges((count) => count + 1);

  useEffect(() => mine.desk.use(transport), [mine, transport]);
  const client = useMemo(() => createChatClient(transport), [transport]);
  const row = useChatEntry(client, address.session);
  const { state: computers, current } = useComputers();
  const reads = useMemo(() => (transport ? createChatsApi(transport) : { agents: unpaired, harnesses: unpaired, models: unpaired }), [transport]);
  const onBack = beside ? undefined : () => navigate("/chat");
  // Android's own Back does what the button in the header does: the open chat has no page of its own in the history.
  const covers = useActive() && !beside && (address.session !== undefined || isNewChat(address));
  useEffect(() => {
    if (!covers) {
      return undefined;
    }
    const pressed = BackHandler.addEventListener("hardwareBackPress", () => {
      navigate("/chat");
      return true;
    });
    return () => pressed.remove();
  }, [covers, navigate]);

  if (transport === null) {
    return <NoKey place="chats" />;
  }
  const open = address.session ? (
    <Chat
      key={address.session}
      client={client}
      desk={mine.desk}
      row={row}
      navigate={navigate}
      selected={address.session}
      computer={computers.data?.find((entry) => entry.id === current)?.name}
      onBack={onBack}
      onChanged={changed}
    />
  ) : isNewChat(address) ? (
    <NewChat
      key={`${address.agent ?? ""} ${address.draft ?? ""}`}
      api={reads}
      start={async (text, options) => {
        const reply = await startChat(transport, text, options);
        mine.desk.begin(reply);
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

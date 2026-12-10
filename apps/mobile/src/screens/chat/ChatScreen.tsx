import { useMemo } from "react";
import { createChatReads } from "../../api/bots";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import type { ChatApi } from "../../design/contract/chat";
import { useOpenAddress } from "../app-shell/AppShell";
import { nowIso, unpaired } from "../runs/useResearch";
import { Chat } from "./Chat";
import { streamSend } from "./send";

// S-24 over the paired PC: the reads of `api/bots.ts`, the stream of `send.ts`, and the app's router. `selected` is the
// chat in the address (`/chat?session=…` or `/chat/<session>`).

/** The design's chat API over one transport. Nothing here reads in the background: another client's changes are not
 * listened to (Spec 30 section 6.8), so `subscribe` has nothing to subscribe to. */
export function chatApiOf(transport: Transport | null): ChatApi {
  if (!transport) {
    return { view: unpaired, search: unpaired, harnesses: unpaired, newSession: unpaired, rename: unpaired, remove: unpaired, send: unpaired, subscribe: () => () => undefined };
  }
  return { ...createChatReads(transport), send: streamSend(transport), subscribe: () => () => undefined };
}

export function useChatApi(): ChatApi {
  const { transport } = useConnection();
  return useMemo(() => chatApiOf(transport), [transport]);
}

export function ChatScreen({ selected }: { selected?: string | undefined }) {
  const api = useChatApi();
  const navigate = useOpenAddress();
  return <Chat api={api} now={nowIso} navigate={navigate} selected={selected} />;
}

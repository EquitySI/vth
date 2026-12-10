import { useEffect } from "react";
import type { BotsApi } from "../../api/bots";
import { Notice, Screen, Skeleton } from "../../design/primitives";
import { chatAddress } from "../chat/context";
import { nowIso, unpaired } from "../runs/useResearch";
import { useResource } from "../shared/resource";

// `/bots/<id>/chat`, a link of today: the bot's latest chat, or a new one with it, opened in Chat.

export interface BotChatProps {
  api: BotsApi | null;
  id: string;
  /** Replace this page with an address of the app, so Back does not return here. */
  replace: (address: string) => void;
  onBack?: (() => void) | undefined;
}

export function BotChat({ api, id, replace, onBack }: BotChatProps) {
  const resource = useResource((signal) => (api ? api.chatOf(id, signal) : unpaired()), { now: nowIso });
  const session = resource.state.data;
  useEffect(() => {
    if (session) {
      replace(chatAddress(session));
    }
    // Opens once, when the chat is known.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);
  const back = onBack ? { label: "Bot", onPress: onBack } : undefined;
  return (
    <Screen title="Chat" large back={back}>
      {resource.state.data === null && resource.state.error ? (
        <Notice tone="danger" title="The chat did not open" action={{ label: "Try again", onPress: resource.retry }}>
          {resource.state.error.message}
        </Notice>
      ) : (
        <Skeleton label="Opening the chat" slow={resource.state.slow} shape="chat" />
      )}
    </Screen>
  );
}

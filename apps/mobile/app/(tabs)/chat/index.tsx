import React from "react";
import { useLocalSearchParams } from "expo-router";
import { ChatScreen } from "../../../src/screens/chat/ChatScreen";
import type { ChatAddress } from "../../../src/screens/chat/newChat";
import { InTabs } from "../../../src/screens/shared/routeChrome";

// `/chat` lists the chats; `/chat?session=<id>` opens one and `/chat?new=1` a new one.
export default function ChatRoute() {
  const { session, new: fresh, agent, draft, show } = useLocalSearchParams<Record<keyof ChatAddress, string>>();
  return (
    <InTabs>
      <ChatScreen address={{ session, new: fresh, agent, draft, show }} />
    </InTabs>
  );
}

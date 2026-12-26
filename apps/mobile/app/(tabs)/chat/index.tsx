import React from "react";
import { useLocalSearchParams } from "expo-router";
import { ChatScreen } from "../../../src/screens/chat/ChatScreen";
import { InTabs } from "../../../src/screens/shared/routeChrome";

// `/chat` lists the chats; `/chat?session=<id>` opens one (the address Chat itself writes).
export default function ChatRoute() {
  const { session } = useLocalSearchParams<{ session?: string }>();
  return (
    <InTabs>
      <ChatScreen selected={session} />
    </InTabs>
  );
}

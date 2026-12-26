import React from "react";
import { useLocalSearchParams } from "expo-router";
import { ChatScreen } from "../../../src/screens/chat/ChatScreen";
import { InTabs } from "../../../src/screens/shared/routeChrome";

// `/chat/<session>`: a link of today. It opens the same Chat with that chat open.
export default function SessionRoute() {
  const { session } = useLocalSearchParams<{ session?: string }>();
  return (
    <InTabs>
      <ChatScreen address={{ session }} />
    </InTabs>
  );
}

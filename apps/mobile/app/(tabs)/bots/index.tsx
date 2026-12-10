import React from "react";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { Bots } from "../../../src/screens/bots/Bots";
import { useBotsApi } from "../../../src/screens/bots/useBots";
import { useChatApi } from "../../../src/screens/chat/ChatScreen";
import { InTabs } from "../../../src/screens/runs/RouteChrome";

export default function BotsRoute() {
  return (
    <InTabs>
      <Bots api={useBotsApi()} chat={useChatApi()} navigate={useOpenAddress()} />
    </InTabs>
  );
}

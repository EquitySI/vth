import React from "react";
import { useLocalSearchParams, useRouter } from "expo-router";
import { BotChat } from "../../../../src/screens/bot-detail/BotChat";
import { useBotsApi } from "../../../../src/screens/bots/useBots";
import { InTabs, useBack } from "../../../../src/screens/shared/routeChrome";

export default function BotChatRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const back = useBack(`/bots/${encodeURIComponent(String(id))}`);
  return (
    <InTabs>
      <BotChat api={useBotsApi()} id={String(id)} replace={(address) => router.replace(address as never)} onBack={back} />
    </InTabs>
  );
}

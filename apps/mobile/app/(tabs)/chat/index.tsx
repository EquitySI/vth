import { useLocalSearchParams } from "expo-router";
import { ChatScreen } from "../../../src/screens/chat/ChatScreen";
import type { ChatAddress } from "../../../src/screens/chat/newChat";

// `/chat` lists the chats; `/chat?session=<id>` opens one and `/chat?new=1` a new one.
export default function ChatRoute() {
  const { session, new: fresh, agent, draft, show } = useLocalSearchParams<Record<keyof ChatAddress, string>>();
  return <ChatScreen address={{ session, new: fresh, agent, draft, show }} />;
}

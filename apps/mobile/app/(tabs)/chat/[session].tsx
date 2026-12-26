import { useLocalSearchParams } from "expo-router";
import { ChatScreen } from "../../../src/screens/chat/ChatScreen";

// `/chat/<session>`: a link of today. It opens the same Chat with that chat open.
export default function SessionRoute() {
  const { session } = useLocalSearchParams<{ session?: string }>();
  return <ChatScreen address={{ session }} />;
}

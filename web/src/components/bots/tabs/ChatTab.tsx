import { BotChatPane } from "../BotChatPane";
import type { BotTabProps } from "./index";

export function ChatTab({ bot }: BotTabProps) {
  return <BotChatPane bot={bot} />;
}

import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { EvalDeltaCard } from "../components/evals/EvalDeltaCard";
import { UpdatingMark } from "../design/primitives";
import { createChatApi } from "../screens/chat/client";
import { Chat as ChatScreen } from "../screens/chat/Chat";
import type { ChatMemory } from "../screens/chat/chat";
import { useClock } from "../screens/schedules/useClock";
import { NowProvider } from "../screens/shared/clock";

/** The chats are read again this often while the page is open, with no mark (Spec 16 section 17.6). */
export const CHAT_REREAD_MS = 15_000;

const nowIso = (): string => new Date().toISOString();

// What was typed and picked outlives the page: going to look at the attached page and back keeps it (until a reload).
let kept: ChatMemory | undefined;
/** Forgets the drafts and the harnesses picked (a test starts from none). */
export function forgetChatMemory(): void {
  kept = undefined;
}

const memory = {
  read: () => kept,
  write: (next: ChatMemory) => {
    kept = next;
  },
};

/** Chat (S-24, `/chat`): the design's screen over `chat sessions`, `chat search` and the streamed `chat send`. The open
 * chat is `?session=` and the attached page `?context=`, so a reload, Back and a link bring the same view. */
export function Chat() {
  const api = useMemo(createChatApi, []);
  const navigate = useNavigate();
  const clock = useClock();
  const [params] = useSearchParams();
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <ChatScreen
        api={api}
        now={nowIso}
        navigate={navigate}
        selected={params.get("session") ?? undefined}
        context={params.get("context") ?? undefined}
        memory={memory}
        refreshMs={CHAT_REREAD_MS}
        after={(sessionId, message) => (message.role === "assistant" ? <EvalDeltaCard sessionId={sessionId} messageId={message.id} /> : null)}
      />
    </NowProvider>
  );
}

import { useEffect, useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { sessionHome } from "../api/dock";
import { EvalDeltaCard } from "../components/evals/EvalDeltaCard";
import { Notice, Screen, Skeleton, UpdatingMark } from "../design/primitives";
import { createChatApi } from "../screens/chat/client";
import { Chat as ChatScreen } from "../screens/chat/Chat";
import type { ChatMemory } from "../screens/chat/chat";
import { chatAddress, contextOf } from "../screens/chat/context";
import { toErrorView, useResource } from "../screens/shared/resource";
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

/** `/chat?bot=<id>`: the Home chat of that bot, which `chat sessions home` starts on the first open. The address is then
 * replaced by the chat's own (`?session=`), so Back leaves the bot's page and a reload shows the same chat. The chat of
 * another bot is never shown in its place. */
function OpenBotChat({ bot, context }: { bot: string; context: string | null }) {
  const navigate = useNavigate();
  const clock = useClock();
  const home = useResource((): Promise<string> => sessionHome(bot).then((found) => found.session.id), { now: nowIso });
  const id = home.state.data;
  useEffect(() => {
    if (id) {
      navigate(chatAddress(id, context), { replace: true });
    }
  }, [id, context, navigate]);
  return (
    <NowProvider now={clock}>
      <Screen title="Chat" large>
        {home.state.status === "loading" || id ? (
          <Skeleton label="Opening the chat" slow={home.state.slow} />
        ) : (
          <Notice
            tone="danger"
            title="The chat did not open"
            action={{ label: "Try again", onPress: home.retry }}
            secondaryAction={{ label: "Back to the bot", onPress: () => navigate(`/agents/${encodeURIComponent(bot)}`) }}
          >
            {home.state.error?.message ?? toErrorView(undefined).message}
          </Notice>
        )}
      </Screen>
    </NowProvider>
  );
}

/** Chat (S-24, `/chat`): the design's screen over `chat sessions`, `chat search` and the streamed `chat send`. The open
 * chat is `?session=` and the attached page `?context=`, so a reload, Back and a link bring the same view. `?bot=` asks
 * for the Home chat of a bot (a bot's page links there when it has no chat yet). */
export function Chat() {
  const [params] = useSearchParams();
  const bot = params.get("bot");
  if (bot && !params.get("session")) {
    return <OpenBotChat key={bot} bot={bot} context={contextOf(params.get("context"))} />;
  }
  return <ChatPage />;
}

function ChatPage() {
  const api = useMemo(createChatApi, []);
  const navigate = useNavigate();
  const clock = useClock();
  const [params] = useSearchParams();
  return (
    // Below 900 px the Open Bot Dock button floats at the right edge (components/dock/BotDock.tsx): the messages keep a gutter for it.
    <div className="contents max-[899px]:[&_[role=log]]:pr-11">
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
    </div>
  );
}

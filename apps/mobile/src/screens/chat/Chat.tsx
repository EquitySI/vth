import { useEffect, useEffectEvent, useRef, useState, useSyncExternalStore } from "react";
import * as Clipboard from "expo-clipboard";
import { OPEN_ON_PC, addressOf } from "../alerts/addresses";
import { useActive } from "../shared/active";
import { nowIso, useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import { AppChatSwitch } from "./AppChatSwitch";
import { ChatView } from "./ChatView";
import { isUnconfirmed, refusalText, titleProblem, type ChatDialog } from "./chat";
import type { ChatClient } from "./client";
import { chatAddress } from "./context";
import { authorName, botName } from "./format";
import type { EngineChoice } from "./modelSheet";
import { newChatAddress } from "./newChat";
import type { Desk } from "./openChats";
import type { ChatRow } from "./useChatEntry";
import { useEngines } from "./useEngines";

// The container of one open chat: reads it, reads it again when a turn ended, and asks the questions (Rename, Delete, Renew
// Home). What is written and sent belongs to the desk above the screens (openChats.ts): it goes on when the person looks
// elsewhere, and is here again when the chat opens.

export interface ChatProps {
  client: ChatClient;
  desk: Desk;
  /** The list of chats, as the place reads it. */
  row: ChatRow;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The chat in the address. Another chat is another `Chat`: the caller gives it a key. */
  selected: string;
  /** The name of the computer. */
  computer?: string | undefined;
  /** The way back to the list; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
  /** The list beside the chat is out of date: a title, a chat or a message changed. */
  onChanged?: (() => void) | undefined;
}

/** How long a line such as "Copied" stays. */
const SAID_MS = 4_000;

/** The pages of the app that a reply may open. A run stays on the computer: what the reply says about it is read there. */
const opensHere = (address: string): boolean => !/^\/(runs|alphas)\b/.test(address) && addressOf(address, "app") !== null;

export function Chat({ client, desk, row, navigate, selected, computer, onBack, onChanged }: ChatProps) {
  const { state, retry, refresh, patch } = useResource((signal) => client.open(selected, signal), { now: nowIso });
  const [chat] = useState(() => desk.open(selected));
  const live = useSyncExternalStore(chat.subscribe, chat.state);
  const answering = useSyncExternalStore(desk.subscribe, desk.answering).find((id) => id !== selected);
  const [dialog, setDialog] = useState<ChatDialog | null>(null);
  const [sheet, setSheet] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const confirming = useRef(false);
  const active = useActive();
  const { data } = state;
  const { entry, sessions } = row;

  // Back on the screen or in the app: read again (never while it is in the background, Spec 30 section 6.8).
  useRefreshOnReturn(active, refresh);

  const seen = data && !state.stale ? data : null;
  useEffect(() => {
    if (seen) {
      chat.seen(seen.session, seen.messages);
    }
  }, [chat, seen]);

  const changed = () => {
    row.refresh();
    onChanged?.();
  };
  const readAgain = useEffectEvent((ended: boolean) => {
    refresh();
    if (ended) {
      changed();
    }
  });
  const { ended, blocked } = live;
  const endedBefore = useRef(ended);
  useEffect(() => {
    if (ended !== endedBefore.current) {
      endedBefore.current = ended;
      readAgain(true);
    }
  }, [ended]);
  // A text waited for a turn of another device: that turn's answer belongs above it.
  const blockedBefore = useRef(blocked);
  useEffect(() => {
    if (blockedBefore.current === "busy" && blocked === null) {
      readAgain(false);
    }
    blockedBefore.current = blocked;
  }, [blocked]);
  // The list says that something happened that this device did not ask for.
  const news = entry && `${entry.state} ${entry.updated_at}`;
  const newsBefore = useRef(news);
  useEffect(() => {
    const before = newsBefore.current;
    newsBefore.current = news;
    if (before !== null && news !== null && news !== before && chat.state().follow.current === null) {
      readAgain(false);
    }
  }, [chat, news]);

  useEffect(() => {
    if (said === null) {
      return undefined;
    }
    const timer = setTimeout(() => setSaid(null), SAID_MS);
    return () => clearTimeout(timer);
  }, [said]);

  const engine: EngineChoice = live.engine ?? { harness: data?.session.harness ?? "", model: data?.session.model || null, level: data?.session.reasoning ?? null };
  const engines = useEngines(client, data ? engine.harness : null);

  const link = (address: string) => {
    const agent = /^\/chat\?bot=([^&#]+)$/.exec(address)?.[1];
    if (agent !== undefined) {
      const latest = (sessions ?? []).filter((session) => session.bot_id === decodeURIComponent(agent)).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))[0];
      navigate(latest ? chatAddress(latest.id) : `/chat?agent=${agent}`);
    } else if (opensHere(address)) {
      navigate(address);
    } else {
      setSaid(OPEN_ON_PC);
    }
  };

  const confirm = () => {
    const form = dialog;
    if (!form || confirming.current) {
      return;
    }
    if (form.kind === "rename" && titleProblem(form.title) !== null) {
      return;
    }
    confirming.current = true;
    setDialog({ ...form, sending: true, refusal: null });
    const done = () => {
      confirming.current = false;
      setDialog(null);
      changed();
    };
    const refused = (error: unknown) => {
      confirming.current = false;
      const view = toErrorView(error);
      const unconfirmed = isUnconfirmed(view.code);
      setDialog({ ...form, sending: false, refusal: refusalText(view), ...(form.kind === "renew" ? { unconfirmed } : {}) });
      if (unconfirmed) {
        changed(); // the list may know more
      }
    };
    if (form.kind === "rename") {
      client.rename(selected, form.title.trim()).then((session) => {
        patch((view) => ({ ...view, session }));
        done();
      }, refused);
    } else if (form.kind === "delete") {
      client.remove(selected).then(() => {
        done();
        navigate("/chat");
      }, refused);
    } else {
      client.renewHome(form.agent.id, form.home).then((home) => {
        done();
        navigate(chatAddress(home.id));
      }, refused);
    }
  };
  const close = () => {
    if (!confirming.current) {
      setDialog(null);
    }
  };

  const session = data?.session;
  const listed = sessions?.find((one) => one.id === selected);
  const bots = data?.bots ?? [];
  const agentId = session?.bot_id ?? null;
  const other = answering === undefined ? undefined : sessions?.find((one) => one.id === answering);
  const newChat = () => navigate(agentId === null ? newChatAddress() : `/chat?agent=${encodeURIComponent(agentId)}`);
  return (
    <>
      <ChatView
        state={state}
        known={listed ? { title: listed.title, agent: listed.bot_id ? "Chat" : "Plain chat" } : null}
        live={live}
        chat={chat}
        entry={entry}
        engines={engines}
        engine={engine}
        computer={computer}
        elsewhere={other ? { id: other.id, title: other.title } : null}
        said={said}
        onLink={link}
        onOpen={(id) => navigate(chatAddress(id))}
        onRetry={(again) => ("id" in again ? chat.retry(again.id) : chat.again(again.text))}
        onBack={onBack}
        handlers={{
          onReload: retry,
          onSwitchChat: sessions ? () => setSheet(true) : undefined,
          onNew: newChat,
          onRename: () => session && setDialog({ kind: "rename", title: session.title, current: session.title, sending: false, refusal: null }),
          onDelete: () => session && setDialog({ kind: "delete", title: session.title, messages: session.message_count, sending: false, refusal: null }),
          onRenew: () =>
            session && agentId !== null && setDialog({ kind: "renew", home: session.id, agent: { id: agentId, name: botName(bots, agentId) }, unconfirmed: false, sending: false, refusal: null }),
          onCopy: () => Clipboard.setStringAsync(chatAddress(selected)).then(
            () => setSaid("Copied"),
            () => setSaid("Could not copy"),
          ),
          onOpenSchedule: ({ bot_id, schedule_id }) => navigate(`/bots/${encodeURIComponent(bot_id ?? "")}/schedule/${encodeURIComponent(schedule_id ?? "")}`),
        }}
        dialog={dialog}
        dialogHandlers={{ onTitle: (title) => setDialog((form) => (form?.kind === "rename" ? { ...form, title, refusal: null } : form)), onConfirm: confirm, onClose: close }}
      />
      {sheet && sessions ? (
        <AppChatSwitch
          client={client}
          sessions={sessions}
          agents={bots}
          current={selected}
          author={session ? authorName(bots, session) : "Chat"}
          onOpen={(id) => navigate(chatAddress(id))}
          onNew={newChat}
          onClose={() => setSheet(false)}
        />
      ) : null}
    </>
  );
}

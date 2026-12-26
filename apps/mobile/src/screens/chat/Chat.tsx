import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { ChatApi, ChatMessageRow } from "../../design/contract/chat";
import { useActive } from "../shared/active";
import { useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import type { ChatDialogHandlers } from "./ChatDialogs";
import { ChatView, type ChatHandlers } from "./ChatView";
import {
  chatReducer,
  refusalText,
  rememberedUi,
  replyTo,
  sendProblem,
  titleProblem,
  withMessage,
  withSession,
  type ChatMemory,
  type Reply,
} from "./chat";
import { engineOf } from "./pickers";

// The container of one open chat: loads its messages, sends a message and streams the reply into it, and runs Rename and
// Delete. A reply belongs to the place, not to this screen: it goes on when the person goes back to the list, and shows
// again when the chat opens.

export interface ChatProps {
  api: ChatApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The chat in the address. Another chat is another `Chat`: the caller gives it a key. */
  selected: string;
  /** The replies on their way, by chat. They outlive the screen. */
  replies: Map<string, Reply>;
  /** Keeps the drafts while the person looks at another page. */
  memory?: { read: () => ChatMemory | undefined; write: (memory: ChatMemory) => void } | undefined;
  /** The way back to the list; left out where the list is beside it. */
  onBack?: (() => void) | undefined;
  /** The list of chats is out of date: a title, a chat or a message changed. */
  onChanged?: (() => void) | undefined;
}

export function Chat({ api, now, navigate, selected, replies, memory, onBack, onChanged }: ChatProps) {
  const [ui, dispatch] = useReducer(chatReducer, undefined, () => rememberedUi(memory?.read()));
  const list = useResource((signal) => api.view(selected, signal), { now });
  const { patch, refresh } = list;
  // Back on the screen or in the app: read again (never while it is in the background, Spec 30 section 6.8).
  useRefreshOnReturn(useActive(), refresh);
  const active = list.state.data?.active ?? null;
  const [reply, setReply] = useState<Reply | null>(() => replies.get(selected) ?? null);
  const sent = useRef(0);

  useEffect(
    () => memory?.write({ drafts: ui.drafts, engines: ui.engines, receipts: ui.receipts }),
    [memory, ui.drafts, ui.engines, ui.receipts],
  );

  // The client counts a turn's time from its start (Spec 16 section 18.24).
  const streams = ui.local?.turn.state === "sending" || ui.local?.turn.state === "streaming";
  useEffect(() => {
    if (!streams) {
      return undefined;
    }
    const timer = setInterval(() => dispatch({ type: "tick" }), 1_000);
    return () => clearInterval(timer);
  }, [streams]);

  // Follows the reply while the chat is open; leaving it stops nothing.
  const ended = useEffectEvent((of: Reply, outcome: Awaited<Reply["result"]> | null, error: unknown) => {
    if (outcome) {
      replies.delete(selected);
      dispatch({ type: "done", reply: outcome.message.id, usage: outcome.usage });
      patch((view) => withMessage(view, selected, outcome.message));
    } else {
      dispatch(of.stopped ? { type: "cancelled" } : { type: "failed", message: toErrorView(error).message });
    }
    refresh();
    onChanged?.();
  });
  useEffect(() => {
    if (!reply) {
      return undefined;
    }
    let here = true;
    dispatch({ type: "following", reply });
    const leave = reply.follow((soFar) => dispatch({ type: "delta", text: soFar }));
    reply.result.then(
      (result) => here && ended(reply, result, null),
      (error: unknown) => here && ended(reply, null, error),
    );
    return () => {
      here = false;
      leave();
    };
  }, [reply]);

  const send = (text: string) => {
    // The reply itself, not the state: a second press can come before the screen is drawn again.
    const running = replies.get(selected)?.endedAt === null;
    if (!active || running || sendProblem(text) !== null) {
      return;
    }
    sent.current += 1;
    const engine = engineOf(active.session, ui.engines);
    const message: ChatMessageRow = {
      id: `m_local_${String(sent.current).padStart(3, "0")}`,
      role: "user",
      content: text,
      created_at: now(),
      harness: engine.harness,
      model: engine.model,
      context: null,
    };
    const next = replyTo(selected, text, (onDelta, signal) => api.send(selected, text, onDelta, signal));
    replies.set(selected, next);
    dispatch({ type: "draft", session: selected, value: "" });
    patch((view) => withMessage(view, selected, message));
    setReply(next);
  };

  const refused = (error: unknown) => dispatch({ type: "dialogRefused", message: refusalText(toErrorView(error)) });
  const confirm = () => {
    const form = ui.dialog;
    if (!form || (form.kind === "rename" && titleProblem(form.title) !== null)) {
      return;
    }
    dispatch({ type: "dialogSending" });
    if (form.kind === "rename") {
      api.rename(form.id, form.title.trim()).then((session) => {
        patch((view) => withSession(view, session));
        dispatch({ type: "closeDialog" });
        onChanged?.();
      }, refused);
    } else {
      api.remove(form.id).then(() => {
        dispatch({ type: "closeDialog" });
        onChanged?.();
        navigate("/chat");
      }, refused);
    }
  };

  const handlers: ChatHandlers = {
    onRetry: list.retry,
    onOpen: (id) => navigate(`/chat?session=${encodeURIComponent(id)}`),
    onNavigate: navigate,
    onContext: () => undefined,
    onDraft: (value) => dispatch({ type: "draft", session: selected, value }),
    onEngine: (value) => dispatch({ type: "engine", session: selected, value }),
    onSend: () => send(ui.drafts[selected] ?? ""),
    onStop: () => replies.get(selected)?.stop(),
    onSendAgain: () => ui.local && send(ui.local.text),
    onRename: () => active && dispatch({ type: "openRename", id: active.session.id, title: active.session.title }),
    onDelete: () => active && dispatch({ type: "openDelete", id: active.session.id, title: active.session.title, messages: active.session.message_count }),
    onOpenSchedule: (session) => navigate(`/bots/${encodeURIComponent(session.bot_id ?? "")}/schedule/${encodeURIComponent(session.schedule_id ?? "")}`),
  };
  const dialog: ChatDialogHandlers = {
    onTitle: (title) => dispatch({ type: "renameTitle", title }),
    onConfirm: confirm,
    onClose: () => dispatch({ type: "closeDialog" }),
  };
  return <ChatView state={list.state} ui={ui} onBack={onBack} handlers={handlers} dialog={dialog} />;
}

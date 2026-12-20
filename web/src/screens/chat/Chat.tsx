import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { ChatApi, ChatMessageRow, ChatSession } from "../../design/contract/chat";
import { ListDetail, PaneProvider, copyText, useDevice } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { ChatDialogs, type ChatDialogHandlers } from "./ChatDialogs";
import { ChatSessions } from "./ChatSessions";
import type { ConversationProps } from "./Conversation";
import { ChatView, type ChatHandlers } from "./ChatView";
import type { ChatPageApi } from "./client";
import type { StoredItem } from "./items";
import { chatAddress, contextOf } from "./context";
import { scheduleAddress } from "../schedules/addresses";
import { authorName, failedReply } from "./format";
import { engineOf, engineValue } from "./pickers";
import { ranText, type SlashName } from "./slash";
import {
  SEARCH_DELAY_MS,
  chatReducer,
  refusalText,
  rememberedUi,
  searchWanted,
  sendProblem,
  titleProblem,
  withMessage,
  withSession,
  withTurn,
  withoutSession,
  type ChatMemory,
} from "./chat";

// The container of S-24: loads the chats and the open conversation, sends a message and streams the reply and the rows
// of its turn into it, applies what another client does while the page is open, and runs search, New chat, New session,
// Rename, Delete and Renew Home. The open
// chat and the attached page are read from the address and written to it. It gets the API and the clock as props,
// so it never imports a mock.

export interface ChatProps {
  api: ChatPageApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The chat in the address: the `session` of `/chat?session=…`. */
  selected?: string | undefined;
  /** The page in the address, as it came: `context`. */
  context?: string | undefined;
  /** Keeps the drafts and picked models while the person looks at another page. */
  memory?: { read: () => ChatMemory | undefined; write: (memory: ChatMemory) => void } | undefined;
  /** A turn of a bot streams in this window; the answer is called when it ends. */
  onStream?: ((bot: string) => () => void) | undefined;
  /** What each bot answers with, for the phone's New chat sheet. */
  engines?: Readonly<Record<string, string>> | undefined;
  /** What the PC adds under a message of the open chat. */
  after?: ConversationProps["after"];
  /** How often the chats are read again while the page is open, with no mark: the PC pushes no event. Not while a reply streams. */
  refreshMs?: number | undefined;
}

export function Chat({ api, now, navigate, selected, context: asked, memory, onStream, engines, refreshMs, after }: ChatProps) {
  const { platform, widthClass } = useDevice();
  const [ui, dispatch] = useReducer(chatReducer, undefined, () => rememberedUi(memory?.read()));
  const open = selected ?? null;
  const context = contextOf(asked);
  const streams = ui.local?.turn.state === "sending" || ui.local?.turn.state === "streaming";
  const list = useResource((signal) => api.view(open, signal), {
    now,
    isEmpty: (view) => view.sessions.length === 0,
    ...(refreshMs === undefined || streams ? {} : { refreshMs }),
  });
  const { patch, refresh } = list;
  const data = list.state.data;
  const active = data?.active ?? null;
  const running = useRef<AbortController | null>(null);
  const sent = useRef(0);
  // The files of the turn this window sent, so Retry sends them again.
  const sentFiles = useRef<readonly string[]>([]);

  // Another chat opened: load it, keeping the list on screen.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    refresh();
  }, [open, refresh]);

  // What another client does: a message, a turn that streams in, a chat that changed.
  const onEvent = useEffectEvent((event: Parameters<Parameters<ChatApi["subscribe"]>[0]>[0]) => {
    if (event.type === "message") {
      patch((view) => withMessage(view, event.session_id, event.message));
    } else if (event.type === "turn") {
      if (ui.local?.session !== event.session_id) {
        patch((view) => withTurn(view, event.session_id, event.turn));
      }
    } else {
      patch((view) => withSession(view, event.session));
    }
  });
  useEffect(() => api.subscribe(onEvent), [api]);

  // The search runs 300 ms after the last key, for two characters or more.
  useEffect(() => {
    const query = ui.query.trim();
    if (!searchWanted(query)) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.search(query, controller.signal).then(
        (hits) => dispatch({ type: "found", query, hits }),
        (error: unknown) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "searchFailed", query, message: toErrorView(error).message });
          }
        },
      );
    }, SEARCH_DELAY_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, ui.query]);

  useEffect(
    () => memory?.write({ drafts: ui.drafts, engines: ui.engines, reasonings: ui.reasonings, receipts: ui.receipts }),
    [memory, ui.drafts, ui.engines, ui.reasonings, ui.receipts],
  );

  // The client counts a turn's time from its start (Spec 16 section 18.24).
  useEffect(() => {
    if (!streams) {
      return undefined;
    }
    const timer = setInterval(() => dispatch({ type: "tick" }), 1_000);
    return () => clearInterval(timer);
  }, [streams]);

  // Leaving the page stops the reply it is waiting for.
  useEffect(() => () => running.current?.abort(), []);

  const send = (sessionId: string, text: string, files: readonly string[] = []) => {
    if (!active || sendProblem(text) !== null) {
      return;
    }
    sentFiles.current = files;
    const controller = new AbortController();
    running.current = controller;
    sent.current += 1;
    const engine = engineOf(active.session, ui.engines);
    // Only the PC sends a page (Spec 16 section 12.2); until the server answers, the message shows its address.
    const page = platform === "pc" ? context : null;
    const message: ChatMessageRow = {
      id: `m_local_${String(sent.current).padStart(3, "0")}`,
      role: "user",
      content: text,
      created_at: now(),
      harness: engine.harness,
      model: engine.model,
      context: page ? { url: page, kind: "page", summary: [], bytes: 0, truncated: false, redacted: 0, sent_to: engine.harness } : null,
    };
    dispatch({ type: "sending", session: sessionId, text, at: message.created_at });
    patch((view) => withMessage(view, sessionId, message));
    const level = ui.reasonings[sessionId];
    const options = {
      context_url: page,
      ...(ui.engines[sessionId] ? { harness: engine.harness, model: engine.model } : {}),
      ...(level ? { reasoning: level } : {}),
      ...(files.length > 0 ? { files } : {}),
    };
    const bot = active.session.bot_id;
    const finished = bot ? onStream?.(bot) : undefined;
    const onItem = (item: StoredItem) => dispatch({ type: "item", item });
    api.send(sessionId, text, (soFar) => dispatch({ type: "delta", text: soFar }), controller.signal, options, onItem).then(
      (result) => {
        finished?.();
        dispatch({ type: "done", reply: result.message.id, usage: result.usage });
        patch((view) => withMessage(view, sessionId, result.message));
        refresh();
      },
      (error: unknown) => {
        finished?.();
        dispatch(controller.signal.aborted ? { type: "cancelled" } : { type: "failed", message: toErrorView(error).message });
        refresh();
      },
    );
  };

  const openNew = () => {
    const bot = active?.session.bot_id ?? "";
    const enabled = data?.bots.find((entry) => entry.id === bot)?.enabled === true;
    dispatch({ type: "openNew", bot: enabled ? bot : "" });
    api.harnesses().then(
      (harnesses) => dispatch({ type: "harnesses", harnesses }),
      (error: unknown) => dispatch({ type: "dialogRefused", message: refusalText(toErrorView(error)) }),
    );
  };

  const refused = (error: unknown) => dispatch({ type: "dialogRefused", message: refusalText(toErrorView(error)) });

  // New chat: with a bot, or "" for a plain chat with the harness of the form.
  const start = (bot: string, harness: string) => {
    dispatch({ type: "dialogSending" });
    api.newSession({ bot_id: bot === "" ? null : bot, harness: bot === "" ? harness : null }).then((session: ChatSession) => {
      patch((view) => withSession(view, session));
      dispatch({ type: "closeDialog" });
      navigate(chatAddress(session.id, context));
    }, refused);
  };

  const confirm = () => {
    const form = ui.dialog;
    if (!form) {
      return;
    }
    if (form.kind === "new") {
      start(form.bot, form.harness);
    } else if (form.kind === "rename") {
      if (titleProblem(form.title) !== null) {
        return;
      }
      dispatch({ type: "dialogSending" });
      api.rename(form.id, form.title.trim()).then((session) => {
        patch((view) => withSession(view, session));
        dispatch({ type: "closeDialog" });
      }, refused);
    } else if (form.kind === "renew") {
      const renew = api.renew;
      if (!renew) {
        return;
      }
      dispatch({ type: "dialogSending" });
      renew(form.bot, form.home).then((session) => {
        patch((view) => withSession(withSession(view, session), { ...(view.sessions.find((entry) => entry.id === form.home) ?? session), home: false }));
        dispatch({ type: "closeDialog" });
        dispatch({ type: "ran", session: session.id, text: "Home was renewed. The Home it replaces is kept in All chats." });
        navigate(chatAddress(session.id, context));
      }, refused);
    } else {
      dispatch({ type: "dialogSending" });
      api.remove(form.id).then(() => {
        patch((view) => withoutSession(view, form.id));
        dispatch({ type: "closeDialog" });
        if (open === form.id) {
          navigate(chatAddress(null, context));
        } else {
          refresh();
        }
      }, refused);
    }
  };

  // An app command of the `/` menu: the line it says goes under the composer, then it does what it names.
  const command = (name: SlashName, arg: string) => {
    if (!active) {
      return;
    }
    const id = active.session.id;
    const bot = active.session.bot_id;
    const engine = engineOf(active.session, ui.engines);
    dispatch({ type: "ran", session: id, text: ranText(name, arg, authorName(data?.bots ?? [], active.session)) });
    if (name === "harness") {
      dispatch({ type: "engine", session: id, value: engineValue({ harness: arg, model: "default" }) });
    } else if (name === "model") {
      dispatch({ type: "engine", session: id, value: engineValue({ harness: engine.harness, model: arg }) });
    } else if (name === "effort") {
      dispatch({ type: "reasoning", session: id, value: arg });
    } else if (name === "clear") {
      dispatch({ type: "clear", session: id, count: active.messages.length });
    } else if (name === "skills" && bot !== null) {
      navigate(`/agents/${encodeURIComponent(bot)}?tab=skills`);
    } else if (name === "new") {
      api.newSession({ bot_id: bot, harness: bot === null ? engine.harness : null }).then(
        (session: ChatSession) => {
          patch((view) => withSession(view, session));
          navigate(chatAddress(session.id, context));
        },
        (error: unknown) => dispatch({ type: "ran", session: id, text: refusalText(toErrorView(error)) }),
      );
    }
  };

  // A session of the open agent (or a plain chat) with the harness picked in New session.
  const newSession = (harness: string) => {
    if (!active) {
      return;
    }
    const id = active.session.id;
    api.newSession({ bot_id: active.session.bot_id, harness }).then(
      (session: ChatSession) => {
        patch((view) => withSession(view, session));
        navigate(chatAddress(session.id, context));
      },
      (error: unknown) => dispatch({ type: "ran", session: id, text: refusalText(toErrorView(error)) }),
    );
  };

  // The failure row's Switch harness: the next harness that can answer takes the chat's next message.
  const switchHarness = () => {
    if (!active || !data) {
      return;
    }
    const current = engineOf(active.session, ui.engines).harness;
    const next = data.harnesses.find((harness) => harness.ready && harness.name !== current);
    const id = active.session.id;
    if (!next) {
      dispatch({ type: "ran", session: id, text: "No other harness is ready on this computer." });
      return;
    }
    dispatch({ type: "engine", session: id, value: engineValue({ harness: next.name, model: "default" }) });
    dispatch({ type: "ran", session: id, text: `Harness switched to ${next.display_name}. Send the message again with it.` });
  };

  const addFile = api.addFile;
  const handlers: ChatHandlers = {
    onCommand: command,
    onSwitchHarness: switchHarness,
    onNewSession: newSession,
    onRenew: api.renew
      ? (home) => home.bot_id !== null && dispatch({ type: "openRenew", bot: home.bot_id, home: home.id, name: authorName(data?.bots ?? [], home) })
      : undefined,
    onCopy: (address) => {
      const id = active?.session.id;
      void copyText(new URL(address, window.location.origin).href).then((copied) => {
        if (id) {
          dispatch({ type: "ran", session: id, text: copied ? "The chat's address was copied." : "This browser does not allow copying here." });
        }
      });
    },
    onRetry: list.retry,
    onSearch: (value) => dispatch({ type: "query", value }),
    onNew: openNew,
    onOpen: (id) => navigate(chatAddress(id, context)),
    onNavigate: navigate,
    onContext: (address) => navigate(chatAddress(active?.session.id ?? open, address)),
    onDraft: (value) => active && dispatch({ type: "draft", session: active.session.id, value }),
    onEngine: (value) => active && dispatch({ type: "engine", session: active.session.id, value }),
    onReasoning: (value) => active && dispatch({ type: "reasoning", session: active.session.id, value }),
    // A queued follow-up comes with its text: what is being typed stays in the box.
    onSend: (message) => {
      if (!active) {
        return;
      }
      const id = active.session.id;
      const draft = ui.drafts[id] ?? "";
      send(id, (message?.text ?? draft).trim(), message?.files);
      if (message?.text !== undefined && draft !== "") {
        dispatch({ type: "draft", session: id, value: draft });
      }
    },
    onUpload: addFile && active ? (name, base64) => addFile(active.session.id, name, base64) : undefined,
    onStop: () => running.current?.abort(),
    // A turn of this window sends its text again; after a reload there is only the stored marker, and the message before it is sent.
    onSendAgain: () => {
      if (ui.local) {
        send(ui.local.session, ui.local.text, sentFiles.current);
      } else if (active) {
        const asked = failedReply(active.messages)?.asked;
        if (asked) {
          send(active.session.id, asked);
        }
      }
    },
    onRename: () => active && dispatch({ type: "openRename", id: active.session.id, title: active.session.title }),
    onDelete: () => active && dispatch({ type: "openDelete", id: active.session.id, title: active.session.title, messages: active.session.message_count }),
    onOpenSchedule: (session) => session.bot_id !== null && session.schedule_id !== null && navigate(scheduleAddress(session.bot_id, session.schedule_id)),
  };
  const dialog: ChatDialogHandlers = {
    onBot: (bot) => dispatch({ type: "newBot", bot }),
    onHarness: (harness) => dispatch({ type: "newHarness", harness }),
    onTitle: (title) => dispatch({ type: "renameTitle", title }),
    onConfirm: confirm,
    onStart: (bot) => {
      if (ui.dialog?.kind === "new") {
        dispatch({ type: "newBot", bot });
        start(bot, ui.dialog.harness);
      }
    },
    onClose: () => dispatch({ type: "closeDialog" }),
  };
  const conversation = (
    <ChatView
      state={list.state}
      ui={ui}
      selected={open}
      context={context}
      engines={engines}
      after={after}
      onBack={platform === "app" && widthClass === "phone" ? () => navigate("/chat") : undefined}
      handlers={handlers}
      dialog={dialog}
    />
  );
  if (platform !== "app") {
    return conversation;
  }
  const sessions = (
    <ChatSessions
      state={list.state}
      ui={ui}
      current={widthClass === "phone" ? undefined : (open ?? active?.session.id)}
      onRetry={handlers.onRetry}
      onSearch={handlers.onSearch}
      onNew={handlers.onNew}
      onOpen={handlers.onOpen}
    />
  );
  // A phone shows the list, then the chat that was picked; a tablet shows them side by side.
  if (widthClass === "phone") {
    return open !== null ? (
      conversation
    ) : (
      <>
        {sessions}
        <ChatDialogs dialog={ui.dialog} bots={data?.bots ?? []} engines={engines} handlers={dialog} />
      </>
    );
  }
  return <ListDetail widthClass={widthClass} list={<PaneProvider focused={false}>{sessions}</PaneProvider>} detail={conversation} />;
}

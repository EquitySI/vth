import { useRef, useState } from "react";
import type { ChatApi } from "../../design/contract/chat";
import { ApiError } from "../../design/contract/common";
import type { DockView as DockData } from "../../design/contract/workspace";
import { toErrorView, useResource } from "../shared/resource";
import { nowIso } from "../runs/useResearch";
import { DockView } from "./DockView";
import { dockBotOf, dockReducer, dockViewOf, latestOf } from "./dock";

// The chat side panel as a container (S-25, Spec 39 section 9.3): the first bot that is on, its newest chat and a
// composer that sends the same `chat send` as Chat, with no page and no harness picker. It reads once when it opens.

export interface ChatDockProps {
  api: ChatApi;
  navigate: (address: string) => void;
  onClose: () => void;
}

export function ChatDock({ api, navigate, onClose }: ChatDockProps) {
  const [draft, setDraft] = useState("");
  /** The reply the panel is waiting for, and the chat it belongs to. */
  const running = useRef<{ session: string; controller: AbortController } | null>(null);
  const sent = useRef(0);
  const resource = useResource<DockData>(
    async (signal) => {
      const base = await api.view(null, signal);
      const bot = dockBotOf(base);
      if (!bot) {
        throw new ApiError({ code: "NOT_FOUND", message: "No bot is on to chat with.", problems: [], retryable: false, command: null });
      }
      const session = latestOf(base, bot.id);
      const view = session ? await api.view(session, signal) : base;
      return dockViewOf(view, bot, (bot as { engine?: string | null }).engine ?? null);
    },
    { now: nowIso },
  );
  const { patch } = resource;
  const data = resource.state.data;

  const open = async (id: string) => {
    patch((view) => dockReducer(view, { type: "session", id }));
    try {
      const full = await api.view(id);
      const bot = dockBotOf(full);
      if (bot) {
        patch(() => dockViewOf(full, bot, (bot as { engine?: string | null }).engine ?? null));
      }
    } catch (error) {
      patch((view) => dockReducer(view, { type: "failed", message: toErrorView(error).message }));
    }
  };

  const send = () => {
    const text = draft.trim();
    const session = data?.active_session;
    if (!data || !session || text === "" || data.turn?.state === "streaming") {
      return;
    }
    // The ref, not the state: a second press can come before the panel is drawn again.
    if (running.current?.session === session) {
      return;
    }
    const controller = new AbortController();
    const mine = { session, controller };
    running.current = mine;
    const settled = () => {
      if (running.current === mine) {
        running.current = null;
      }
    };
    sent.current += 1;
    setDraft("");
    patch((view) => dockReducer(view, { type: "send", text, at: nowIso(), id: `m_dock_${sent.current}` }));
    api.send(session, text, (soFar) => patch((view) => dockReducer(view, { type: "stream", text: soFar })), controller.signal).then(
      (result) => {
        settled();
        patch((view) => dockReducer(view, { type: "done", at: nowIso(), id: result.message.id, content: result.message.content }));
      },
      (error: unknown) => {
        settled();
        patch((view) => dockReducer(view, controller.signal.aborted ? { type: "cancelled" } : { type: "failed", message: toErrorView(error).message }));
      },
    );
  };

  const newSession = () => {
    if (!data) {
      return;
    }
    api.newSession({ bot_id: data.bot.id, harness: null }).then(
      (session) => open(session.id),
      (error: unknown) => patch((view) => dockReducer(view, { type: "failed", message: toErrorView(error).message })),
    );
  };

  return (
    <DockView
      state={resource.state}
      draft={draft}
      onDraft={setDraft}
      onSend={send}
      onStop={() => running.current?.controller.abort()}
      onClose={onClose}
      onSendContext={() => undefined}
      onSession={(id) => void open(id)}
      onNewSession={newSession}
      onNavigate={navigate}
    />
  );
}

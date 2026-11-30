import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot as BotIcon, Menu, Plus } from "lucide-react";
import { useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { BotInfo } from "../../api/bots-types";
import { chatSendArgv, chatSessionDelete, chatSessionShow, chatSessionsList } from "../../api/commands";
import { useI18n } from "../../lib/i18n";
import { Composer } from "../chat/Composer";
import { SessionList } from "../chat/SessionList";
import { Transcript } from "../chat/Transcript";
import { useChatTurn } from "../chat/useChatTurn";
import { Loading } from "../ui";
import { EvalDeltaCard } from "../evals/EvalDeltaCard";

export interface BotChatPaneProps {
  bot: BotInfo;
}

/** The chat of one bot: the shared chat parts, with the bot's own harness and the session in the URL. */
export function BotChatPane({ bot }: BotChatPaneProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const sessionId = searchParams.get("session");
  const sessionRef = useRef<string | null>(sessionId);
  sessionRef.current = sessionId;

  const selectSession = (id: string | null) => {
    sessionRef.current = id;
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("session", id);
      else next.delete("session");
      return next;
    });
  };

  const sessionsQuery = useQuery({
    queryKey: ["chat-sessions", bot.id],
    queryFn: () => chatSessionsList(100, bot.id),
    staleTime: 5_000,
  });
  const sessions = sessionsQuery.data ?? [];

  const detailQuery = useQuery({
    queryKey: ["chat-session", sessionId],
    queryFn: () => chatSessionShow(sessionId as string),
    enabled: Boolean(sessionId),
  });
  const messages = detailQuery.data?.messages ?? [];

  const { turn, busy, send, stop, clear } = useChatTurn({
    onSession: (id) => {
      if (!sessionRef.current) selectSession(id);
    },
    onSettled: async (id) => {
      await qc.invalidateQueries({ queryKey: ["chat-sessions", bot.id] });
      if (id) await qc.invalidateQueries({ queryKey: ["chat-session", id] });
    },
  });

  const [input, setInput] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);

  const openSession = (id: string | null) => {
    clear();
    selectSession(id);
    setDrawerOpen(false);
  };

  const sendText = (text: string) => {
    if (!text.trim() || busy || !bot.enabled) return;
    const isNew = !sessionRef.current;
    void send(text, chatSendArgv({ sessionId: sessionRef.current, prompt: text, isNew, bot: isNew ? bot.id : undefined }));
  };

  const list = (
    <SessionList
      sessions={sessions}
      selectedId={sessionId}
      onSelect={openSession}
      onDelete={async (id) => {
        await chatSessionDelete(id);
        if (sessionRef.current === id) openSession(null);
        await qc.invalidateQueries({ queryKey: ["chat-sessions", bot.id] });
      }}
      empty={t("botChat.noChats")}
      detail={(s) => (
        <>
          <span>{t("botChat.msgs", { n: s.message_count })}</span>
          <span>·</span>
          <span>{new Date(s.updated_at).toLocaleTimeString()}</span>
        </>
      )}
      header={
        <button
          type="button"
          className="btn btn-primary flex w-full items-center justify-center gap-2"
          onClick={() => {
            openSession(null);
            setInput("");
          }}
          disabled={!bot.enabled}
          title={!bot.enabled ? t("botChat.disabled") : undefined}
        >
          <Plus size={16} /> {t("botChat.newChat")}
        </button>
      }
      override={
        sessionsQuery.isLoading ? (
          <Loading label={t("botChat.loadingChats")} />
        ) : sessionsQuery.isError ? (
          <div className="p-3 text-center">
            <p className="text-xs text-bad">{sessionsQuery.error instanceof Error ? sessionsQuery.error.message : t("botChat.errorChats")}</p>
            <button type="button" onClick={() => void sessionsQuery.refetch()} className="btn btn-sm mt-2 text-xs">
              {t("bots.retry")}
            </button>
          </div>
        ) : undefined
      }
    />
  );

  return (
    <div className="flex h-[calc(100dvh-220px)] min-h-[420px] gap-4 overflow-hidden">
      <aside className="hidden w-72 shrink-0 flex-col rounded-xl border border-line bg-panel md:flex">{list}</aside>
      {drawerOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label={t("chat.sessions")}>
          <div className="flex w-72 max-w-[85vw] flex-col border-r border-line bg-panel">{list}</div>
          <button type="button" className="flex-1 bg-black/50" aria-label={t("chat.closeSessions")} onClick={() => setDrawerOpen(false)} />
        </div>
      )}

      <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-line bg-panel">
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-bg/50 px-3 py-2 text-xs md:px-4">
          <button type="button" className="iconbtn md:hidden" onClick={() => setDrawerOpen(true)} aria-label={t("chat.sessions")}>
            <Menu size={16} />
          </button>
          <span className="font-semibold text-fg">{bot.name}</span>
          <span className="font-mono text-[11px] text-muted">@{bot.id}</span>
          <span className="text-muted">·</span>
          <span className="text-[11px] text-muted">
            {bot.harness.name ?? t("bots.default")} · {bot.harness.model ?? t("bots.default")}
          </span>
          {sessionId && <span className="ml-auto hidden text-muted md:inline">{t("botChat.session", { id: sessionId })}</span>}
        </div>

        <Transcript
          messages={sessionId ? messages : []}
          turn={turn}
          onRetry={turn ? () => sendText(turn.prompt) : undefined}
          after={(m) => (m.role === "assistant" ? <EvalDeltaCard sessionId={sessionId} messageId={m.id} /> : null)}
          loading={detailQuery.isLoading && sessionId ? <Loading label={t("botChat.loadingMessages")} /> : undefined}
          empty={
            <div className="flex h-full flex-col items-center justify-center text-center text-muted">
              <BotIcon size={40} className="mb-2 text-line" />
              <div className="text-sm font-medium">{t("botChat.ready", { name: bot.name })}</div>
              <div className="mt-1 max-w-sm text-xs text-muted">{bot.description || t("botChat.readyAbout")}</div>
              {!bot.enabled && <div className="mt-2 text-xs text-warn">{t("botChat.disabled")}</div>}
            </div>
          }
        />

        <Composer
          value={input}
          onChange={setInput}
          onSend={() => {
            sendText(input);
            setInput("");
          }}
          onStop={stop}
          busy={busy}
          disabled={!bot.enabled}
          label={t("botChat.promptFor", { name: bot.name })}
          placeholder={bot.enabled ? t("botChat.placeholder") : t("botChat.disabled")}
        />
      </section>
    </div>
  );
}

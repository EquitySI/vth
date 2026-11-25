import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot as BotIcon, Plus, Send, Square, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { BotInfo } from "../../api/bots-types";
import { stream } from "../../api/cli";
import {
  type ChatSession,
  chatSendArgv,
  chatSessionDelete,
  chatSessionShow,
  chatSessionsList,
} from "../../api/commands";
import { type StreamHandle } from "../../api/transport";
import { useI18n } from "../../lib/i18n";
import { Badge, Loading } from "../ui";

export interface BotChatPaneProps {
  bot: BotInfo;
}

export function BotChatPane({ bot }: BotChatPaneProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const urlSession = searchParams.get("session");
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(urlSession);

  // Sync selectedSessionId with URL if changed externally
  useEffect(() => {
    setSelectedSessionId(urlSession);
  }, [urlSession]);

  const selectSession = (id: string | null) => {
    setSelectedSessionId(id);
    const next = new URLSearchParams(searchParams);
    if (id) {
      next.set("session", id);
    } else {
      next.delete("session");
    }
    setSearchParams(next);
  };

  // Bot sessions list query
  const sessionsQuery = useQuery({
    queryKey: ["chat-sessions", bot.id],
    queryFn: () => chatSessionsList(100, bot.id),
    staleTime: 5_000,
  });

  const sessions = sessionsQuery.data ?? [];

  // Detail query for active session
  const sessionDetailQuery = useQuery({
    queryKey: ["chat-session", selectedSessionId],
    queryFn: () => chatSessionShow(selectedSessionId!),
    enabled: Boolean(selectedSessionId),
  });

  const messages = sessionDetailQuery.data?.messages ?? [];

  // Active chat state
  const [inputPrompt, setInputPrompt] = useState("");
  const [streamingText, setStreamingText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const streamHandleRef = useRef<StreamHandle | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, streamingText, notice]);

  const handleNewChat = () => {
    selectSession(null);
    setStreamingText("");
    setInputPrompt("");
    setNotice(null);
  };

  const handleDeleteSession = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    try {
      await chatSessionDelete(id);
      if (selectedSessionId === id) {
        selectSession(null);
      }
      await qc.invalidateQueries({ queryKey: ["chat-sessions", bot.id] });
    } catch (err) {
      alert(String(err));
    }
  };

  const handleSend = async () => {
    const text = inputPrompt.trim();
    if (!text || isSending || !bot.enabled) return;

    setIsSending(true);
    setStreamingText("");
    setInputPrompt("");
    setNotice(null);

    const isNew = !selectedSessionId;
    const argv = chatSendArgv({
      sessionId: selectedSessionId,
      prompt: text,
      isNew,
      bot: isNew ? bot.id : undefined,
    });

    try {
      const handle = await stream(argv, (ev) => {
        if (ev.event === "notice" && typeof ev.message === "string") {
          setNotice(ev.message);
        } else if (ev.event === "delta" && typeof ev.text === "string") {
          setStreamingText((prev) => prev + ev.text);
        } else if (ev.event === "start" && ev.session && typeof ev.session.id === "string") {
          if (!selectedSessionId) {
            selectSession(ev.session.id);
          }
        }
      });
      streamHandleRef.current = handle;
      const finalEnvelope = await handle.done;
      if (finalEnvelope.ok && finalEnvelope.data) {
        const data = finalEnvelope.data as { session?: ChatSession };
        if (data.session?.id && !selectedSessionId) {
          selectSession(data.session.id);
        }
      }
    } catch (err) {
      setStreamingText((prev) => prev + `\n\n${t("botChat.errorLine", { error: String(err) })}`);
    } finally {
      setIsSending(false);
      streamHandleRef.current = null;
      await qc.invalidateQueries({ queryKey: ["chat-sessions", bot.id] });
      if (selectedSessionId) {
        await qc.invalidateQueries({ queryKey: ["chat-session", selectedSessionId] });
      }
    }
  };

  const handleStop = () => {
    if (streamHandleRef.current) {
      streamHandleRef.current.cancel();
      setIsSending(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-220px)] min-h-[500px] gap-4 overflow-hidden">
      {/* Left Sidebar: Sessions list */}
      <div className="flex w-72 shrink-0 flex-col rounded-xl border border-line bg-panel">
        <div className="border-b border-line p-3">
          <button
            type="button"
            className="btn btn-primary flex w-full items-center justify-center gap-2"
            onClick={handleNewChat}
            disabled={!bot.enabled}
            title={!bot.enabled ? t("botChat.disabled") : undefined}
          >
            <Plus size={16} /> {t("botChat.newChat")}
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2">
          {sessionsQuery.isLoading ? (
            <Loading label={t("botChat.loadingChats")} />
          ) : sessionsQuery.isError ? (
            <div className="p-3 text-center">
              <p className="text-bad text-xs">
                {sessionsQuery.error instanceof Error ? sessionsQuery.error.message : t("botChat.errorChats")}
              </p>
              <button
                type="button"
                onClick={() => void sessionsQuery.refetch()}
                className="btn btn-sm mt-2 text-xs"
              >
                {t("bots.retry")}
              </button>
            </div>
          ) : sessions.length === 0 ? (
            <div className="p-4 text-center text-xs text-muted">{t("botChat.noChats")}</div>
          ) : (
            <div className="space-y-1">
              {sessions.map((s) => (
                <div
                  key={s.id}
                  onClick={() => selectSession(s.id)}
                  className={`group flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                    selectedSessionId === s.id
                      ? "bg-accent-bg text-fg font-medium"
                      : "text-muted hover:bg-hover hover:text-fg"
                  }`}
                >
                  <div className="min-w-0 flex-1 truncate pr-2">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate">{s.title || t("botChat.untitled")}</span>
                      {s.schedule_id && (
                        <Badge kind="accent" title={s.schedule_id}>
                          {t("botChat.scheduled")}
                        </Badge>
                      )}
                    </div>
                    <div className="text-[10px] text-muted flex items-center gap-1.5 mt-0.5">
                      <span>{t("botChat.msgs", { n: s.message_count })}</span>
                      <span>·</span>
                      <span>{new Date(s.updated_at).toLocaleTimeString()}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => void handleDeleteSession(e, s.id)}
                    className="opacity-0 group-hover:opacity-100 hover:text-bad p-1"
                    title={t("botChat.deleteSession")}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Right Area: Conversation & Prompt */}
      <div className="flex flex-1 flex-col rounded-xl border border-line bg-panel overflow-hidden">
        {/* Top Header */}
        <div className="flex items-center justify-between border-b border-line bg-bg/50 px-4 py-2.5">
          <div className="flex items-center gap-2 text-xs">
            <span className="font-semibold text-fg">{bot.name}</span>
            <span className="font-mono text-muted text-[11px]">@{bot.id}</span>
            <span className="text-muted">·</span>
            <span className="text-muted text-[11px]">
              {bot.harness.name ?? t("bots.default")} · {bot.harness.model ?? t("bots.default")}
            </span>
          </div>
          {selectedSessionId && (
            <div className="text-xs text-muted">
              <span>{t("botChat.session", { id: selectedSessionId })}</span>
            </div>
          )}
        </div>

        {/* Messages View */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-4">
          {sessionDetailQuery.isLoading && selectedSessionId ? (
            <Loading label={t("botChat.loadingMessages")} />
          ) : messages.length === 0 && !streamingText ? (
            <div className="flex h-full flex-col items-center justify-center text-center text-muted">
              <BotIcon size={40} className="mb-2 text-line" />
              <div className="text-sm font-medium">{t("botChat.ready", { name: bot.name })}</div>
              <div className="text-xs text-muted max-w-sm mt-1">
                {bot.description || t("botChat.readyAbout")}
              </div>
              {!bot.enabled && (
                <div className="mt-2 text-xs text-warn">{t("botChat.disabled")}</div>
              )}
            </div>
          ) : (
            <>
              {messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
                >
                  <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted">
                    <span className="font-semibold uppercase">{m.role}</span>
                    <span>{new Date(m.created_at).toLocaleTimeString()}</span>
                  </div>
                  <div
                    className={`max-w-[85%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                      m.role === "user"
                        ? "bg-accent text-white rounded-br-none"
                        : "bg-hover text-fg rounded-bl-none border border-line"
                    }`}
                  >
                    {m.content}
                  </div>
                </div>
              ))}
            </>
          )}

          {/* Notice warning line above reply */}
          {notice && (
            <div className="flex flex-col items-start">
              <div
                role="alert"
                className="mb-2 max-w-[85%] rounded-lg border border-warn bg-warn-bg px-3 py-2 text-xs text-warn"
              >
                {notice}
              </div>
            </div>
          )}

          {/* In-Flight Streaming Message */}
          {streamingText && (
            <div className="flex flex-col items-start">
              <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted">
                <span className="font-semibold uppercase text-accent">{t("botChat.streaming")}</span>
              </div>
              <div className="max-w-[85%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap bg-hover text-fg rounded-bl-none border border-line">
                {streamingText}
                <span className="inline-block w-1.5 h-3 ml-1 bg-accent animate-pulse" />
              </div>
            </div>
          )}
        </div>

        {/* Bottom Prompt Input Area */}
        <div className="border-t border-line bg-bg/40 p-3">
          <div className="flex gap-2">
            <textarea
              aria-label={t("botChat.promptFor", { name: bot.name })}
              value={inputPrompt}
              onChange={(e) => setInputPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder={
                !bot.enabled
                  ? t("botChat.disabled")
                  : t("botChat.placeholder")
              }
              rows={2}
              disabled={isSending || !bot.enabled}
              className="input flex-1 resize-none text-xs leading-relaxed"
            />
            <div className="flex flex-col gap-1.5 justify-end">
              {isSending ? (
                <button
                  type="button"
                  onClick={handleStop}
                  className="btn bg-bad hover:bg-bad/80 text-white flex items-center gap-1 px-3 py-2 text-xs"
                  title={t("botChat.stopGeneration")}
                >
                  <Square size={14} /> {t("botChat.stop")}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleSend()}
                  disabled={!inputPrompt.trim() || isSending || !bot.enabled}
                  className="btn btn-primary flex items-center gap-1 px-3 py-2 text-xs"
                  title={t("botChat.sendMessage")}
                >
                  <Send size={14} /> {t("botChat.send")}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

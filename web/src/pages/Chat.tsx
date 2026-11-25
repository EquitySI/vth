import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  Plus,
  RefreshCw,
  Search,
  Send,
  Settings as SettingsIcon,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { botsList } from "../api/bots";
import {
  type ChatSession,
  type HarnessInfo,
  chatHarnessSet,
  chatHarnessesList,
  chatModels,
  chatReasoning,
  chatSearch,
  chatSendArgv,
  chatSessionDelete,
  chatSessionShow,
  chatSessionsList,
} from "../api/commands";
import { stream } from "../api/cli";
import { type StreamHandle } from "../api/transport";
import { Page } from "../components/Layout";
import { Badge } from "../components/ui";
import { useI18n } from "../lib/i18n";

export function Chat() {
  const { t } = useI18n();
  const qc = useQueryClient();

  // Bots
  const botsQuery = useQuery({
    queryKey: ["bots"],
    queryFn: () => botsList(),
    staleTime: 30_000,
  });
  const bots = botsQuery.data?.items ?? [];
  const otherEnabledBots = bots
    .filter((b) => b.id !== "father" && b.enabled)
    .sort((a, b) => a.name.localeCompare(b.name));
  const [selectedBot, setSelectedBot] = useState<string>("father");

  // Harnesses & Models
  const harnessesQuery = useQuery({
    queryKey: ["chat-harnesses"],
    queryFn: chatHarnessesList,
    staleTime: 10_000,
  });

  const harnesses = harnessesQuery.data ?? [];
  const [selectedHarness, setSelectedHarness] = useState<string>("agy");

  useEffect(() => {
    if (!selectedHarness && harnesses.length > 0) {
      const ready = harnesses.find((h) => h.status === "ready");
      setSelectedHarness(ready ? ready.name : harnesses[0]?.name ?? "");
    }
  }, [harnesses, selectedHarness]);

  const currentHarness = harnesses.find((h) => h.name === selectedHarness);

  const modelsQuery = useQuery({
    queryKey: ["chat-models", selectedHarness],
    queryFn: () => chatModels(selectedHarness),
    enabled: !!selectedHarness && currentHarness?.status === "ready",
    staleTime: 60_000,
  });

  const models = modelsQuery.data?.items ?? [];
  const modelsSource = modelsQuery.data?.source;
  const modelsNote = modelsQuery.data?.note;
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [customModel, setCustomModel] = useState<string>("");
  const [useCustomModel, setUseCustomModel] = useState<boolean>(false);

  // Reasoning levels
  const [selectedReasoning, setSelectedReasoning] = useState<string>("");
  const [customReasoning, setCustomReasoning] = useState<string>("");
  const [useCustomReasoning, setUseCustomReasoning] = useState<boolean>(false);

  const reasoningQuery = useQuery({
    queryKey: ["chat-reasoning", selectedHarness, selectedModel],
    queryFn: () => chatReasoning(selectedHarness, selectedModel),
    enabled: !!selectedHarness && currentHarness?.status === "ready",
    staleTime: 60_000,
  });

  const currentModelObj = models.find((m) => m.id === selectedModel);
  const reasoningLevels =
    currentModelObj?.reasoning_levels && currentModelObj.reasoning_levels.length > 0
      ? currentModelObj.reasoning_levels
      : reasoningQuery.data?.items ?? [];

  useEffect(() => {
    if (models.length > 0 && !selectedModel) {
      const def = models.find((m) => m.is_default);
      setSelectedModel(def ? def.id : models[0]?.id ?? "");
    }
  }, [models, selectedModel]);

  const handleRefreshModels = async () => {
    if (!selectedHarness) return;
    try {
      const refreshedModels = await chatModels(selectedHarness, true);
      qc.setQueryData(["chat-models", selectedHarness], refreshedModels);
      const refreshedReasoning = await chatReasoning(selectedHarness, selectedModel, true);
      qc.setQueryData(["chat-reasoning", selectedHarness, selectedModel], refreshedReasoning);
    } catch (e) {
      console.error("Refresh failed:", e);
    }
  };

  // Sessions & Search
  const sessionsQuery = useQuery({
    queryKey: ["chat-sessions"],
    queryFn: () => chatSessionsList(100),
    staleTime: 5_000,
  });
  const sessions = sessionsQuery.data ?? [];

  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");

  const searchResultsQuery = useQuery({
    queryKey: ["chat-search", searchQuery],
    queryFn: () => chatSearch(searchQuery),
    enabled: searchQuery.trim().length > 1,
  });

  const sessionDetailQuery = useQuery({
    queryKey: ["chat-session", selectedSessionId],
    queryFn: () => chatSessionShow(selectedSessionId!),
    enabled: !!selectedSessionId,
  });

  const sessionDetail = sessionDetailQuery.data;
  const messages = sessionDetail?.messages ?? [];

  // Active send state
  const [inputPrompt, setInputPrompt] = useState("");
  const [streamingText, setStreamingText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const streamHandleRef = useRef<StreamHandle | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Settings drawer
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [drawerPath, setDrawerPath] = useState("");
  const [drawerModel, setDrawerModel] = useState("");
  const [drawerEnabled, setDrawerEnabled] = useState(true);
  const [drawerArgs, setDrawerArgs] = useState("");
  const [savingSettings, setSavingSettings] = useState(false);

  const openSettings = (harness: HarnessInfo) => {
    setDrawerPath(harness.path ?? "");
    setDrawerModel(harness.default_model ?? "");
    setDrawerEnabled(harness.enabled);
    setDrawerArgs(harness.extra_args.join(" "));
    setSettingsOpen(true);
  };

  const saveSettings = async () => {
    if (!currentHarness) return;
    setSavingSettings(true);
    try {
      const argsList = drawerArgs
        .split(" ")
        .map((a) => a.trim())
        .filter(Boolean);
      await chatHarnessSet(currentHarness.name, {
        path: drawerPath || null,
        model: drawerModel || null,
        enabled: drawerEnabled,
        extra_args: argsList,
      });
      await qc.invalidateQueries({ queryKey: ["chat-harnesses"] });
      await qc.invalidateQueries({ queryKey: ["chat-models", currentHarness.name] });
      setSettingsOpen(false);
    } catch (e) {
      alert(t("chat.saveFailed", { error: String(e) }));
    } finally {
      setSavingSettings(false);
    }
  };

  const handleNewSession = () => {
    setSelectedSessionId(null);
    setSelectedBot("father");
    setStreamingText("");
    setInputPrompt("");
    setNotice(null);
  };

  const handleDeleteSession = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    if (!confirm(t("chat.deleteConfirm"))) return;
    try {
      await chatSessionDelete(id);
      if (selectedSessionId === id) setSelectedSessionId(null);
      await qc.invalidateQueries({ queryKey: ["chat-sessions"] });
    } catch (err) {
      alert(String(err));
    }
  };

  const scrollToBottom = () => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, streamingText]);

  useEffect(() => {
    if (sessionDetail?.session?.reasoning) {
      setSelectedReasoning(sessionDetail.session.reasoning);
    }
  }, [sessionDetail]);

  const handleSend = async () => {
    const text = inputPrompt.trim();
    if (!text || isSending) return;

    const modelToUse = useCustomModel
      ? customModel.trim()
      : selectedModel || currentHarness?.default_model;

    const reasoningToUse = useCustomReasoning
      ? customReasoning.trim()
      : selectedReasoning;

    setIsSending(true);
    setStreamingText("");
    setInputPrompt("");
    setNotice(null);

    const isNew = !selectedSessionId;
    const botToSend = isNew && selectedBot ? selectedBot : undefined;
    const argv = chatSendArgv({
      sessionId: selectedSessionId,
      prompt: text,
      harness: selectedHarness,
      model: modelToUse,
      reasoning: reasoningToUse,
      isNew,
      bot: botToSend,
    });

    try {
      const handle = await stream(argv, (ev) => {
        if (ev.event === "notice" && typeof ev.message === "string") {
          setNotice(ev.message);
        } else if (ev.event === "delta" && typeof ev.text === "string") {
          setStreamingText((prev) => prev + ev.text);
        } else if (ev.event === "start" && ev.session && typeof ev.session.id === "string") {
          if (!selectedSessionId) {
            setSelectedSessionId(ev.session.id);
          }
        }
      });
      streamHandleRef.current = handle;
      const finalEnvelope = await handle.done;
      if (finalEnvelope.ok && finalEnvelope.data) {
        const data = finalEnvelope.data as { session?: ChatSession };
        if (data.session?.id && !selectedSessionId) {
          setSelectedSessionId(data.session.id);
        }
      }
    } catch (err) {
      setStreamingText((prev) => prev + `\n\n${t("botChat.errorLine", { error: String(err) })}`);
    } finally {
      setIsSending(false);
      streamHandleRef.current = null;
      await qc.invalidateQueries({ queryKey: ["chat-sessions"] });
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
    <Page title={t("chat.title")}>
      <div className="flex h-[calc(100vh-140px)] gap-4 overflow-hidden">
        {/* Left Sidebar: Sessions & Search */}
        <div className="flex w-72 shrink-0 flex-col rounded-xl border border-line bg-panel">
          <div className="border-b border-line p-3">
            <button
              className="btn btn-primary flex w-full items-center justify-center gap-2"
              onClick={handleNewSession}
            >
              <Plus size={16} /> {t("chat.newSession")}
            </button>
            <div className="relative mt-2.5">
              <Search size={14} className="absolute left-2.5 top-2.5 text-muted" />
              <input
                type="text"
                placeholder={t("chat.search")}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="input w-full pl-8 text-xs"
              />
              {searchQuery && (
                <button
                  className="absolute right-2 top-2 text-muted hover:text-fg"
                  onClick={() => setSearchQuery("")}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-2">
            {searchQuery ? (
              // Search Results List
              <div className="space-y-1">
                <div className="px-2 py-1 text-xs font-semibold text-muted">{t("chat.searchMatches")}</div>
                {(searchResultsQuery.data ?? []).map((hit) => (
                  <div
                    key={hit.message_id}
                    onClick={() => {
                      setSelectedSessionId(hit.session_id);
                      setSearchQuery("");
                    }}
                    className="cursor-pointer rounded-lg p-2 text-xs hover:bg-hover"
                  >
                    <div className="font-medium text-fg truncate">{hit.session_title}</div>
                    <div className="text-muted line-clamp-2 mt-0.5">{hit.content}</div>
                  </div>
                ))}
                {(searchResultsQuery.data ?? []).length === 0 && (
                  <div className="p-3 text-center text-xs text-muted">{t("chat.noMatches")}</div>
                )}
              </div>
            ) : (
              // Sessions List
              <div className="space-y-1">
                {sessions.map((s) => (
                  <div
                    key={s.id}
                    onClick={() => setSelectedSessionId(s.id)}
                    className={`group flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                      selectedSessionId === s.id
                        ? "bg-accent-bg text-fg font-medium"
                        : "text-muted hover:bg-hover hover:text-fg"
                    }`}
                  >
                    <div className="min-w-0 flex-1 truncate pr-2">
                      <div className="truncate flex items-center gap-1.5">
                        <span className="truncate">{s.title || t("botChat.untitled")}</span>
                        {s.bot_id && (() => {
                          const b = bots.find((item) => item.id === s.bot_id);
                          const botName = b ? b.name : t("chat.deletedBot");
                          return (
                            <Link
                              to={`/bots/${s.bot_id}?tab=chat&session=${s.id}`}
                              onClick={(e) => e.stopPropagation()}
                              className="chip !py-0 text-[10px] text-accent hover:underline shrink-0"
                              title={t("chat.openWorkspace", { name: botName })}
                            >
                              {botName}
                            </Link>
                          );
                        })()}
                        {s.schedule_id && (
                          <Badge kind="accent" title={s.schedule_id}>
                            {t("botChat.scheduled")}
                          </Badge>
                        )}
                      </div>
                      <div className="text-[10px] text-muted flex items-center gap-1.5 mt-0.5">
                        <span>{s.harness}</span>
                        <span>·</span>
                        <span>{t("botChat.msgs", { n: s.message_count })}</span>
                      </div>
                    </div>
                    <button
                      onClick={(e) => handleDeleteSession(e, s.id)}
                      className="opacity-0 group-hover:opacity-100 hover:text-bad p-1"
                      title={t("botChat.deleteSession")}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))}
                {sessions.length === 0 && (
                  <div className="p-4 text-center text-xs text-muted">
                    {t("chat.noSessions")}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Area: Chat Conversation */}
        <div className="flex flex-1 flex-col rounded-xl border border-line bg-panel overflow-hidden">
          {/* Top Controls: Bot, Harness, Model, Settings */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-bg/50 px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-3">
              {/* Bot Picker */}
              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-muted">{t("chat.botColon")}</span>
                <select
                  aria-label={t("chat.bot")}
                  value={selectedBot}
                  onChange={(e) => setSelectedBot(e.target.value)}
                  disabled={!!selectedSessionId}
                  className="input py-1 text-xs font-medium"
                >
                  <option value="father">{t("bots.chiefOfStaff")}</option>
                  {otherEnabledBots.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                  <option value="">{t("chat.noBot")}</option>
                </select>
              </div>

              {/* Harness Picker */}
              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-muted">{t("chat.harnessColon")}</span>
                <select
                  value={selectedHarness}
                  onChange={(e) => {
                    setSelectedHarness(e.target.value);
                    setSelectedModel("");
                  }}
                  className="input py-1 text-xs font-medium"
                >
                  {harnesses.map((h) => (
                    <option key={h.name} value={h.name}>
                      {h.display_name} ({h.status})
                    </option>
                  ))}
                </select>
                {currentHarness && (
                  <span
                    className={`chip !py-0.5 text-[10px] ${
                      currentHarness.status === "ready"
                        ? "bg-good/20 text-good border-good/30"
                        : "bg-bad/20 text-bad border-bad/30"
                    }`}
                  >
                    {currentHarness.status}
                  </span>
                )}
                {currentHarness && (
                  <button
                    onClick={() => openSettings(currentHarness)}
                    className="iconbtn text-muted hover:text-fg"
                    title={t("chat.harnessSettings")}
                  >
                    <SettingsIcon size={14} />
                  </button>
                )}
              </div>

              {/* Model Picker */}
              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-muted">{t("chat.modelColon")}</span>
                {!useCustomModel ? (
                  <select
                    value={selectedModel}
                    onChange={(e) => setSelectedModel(e.target.value)}
                    className="input py-1 text-xs"
                    disabled={models.length === 0}
                  >
                    {models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                    {models.length === 0 && <option value="">{t("chat.noModels")}</option>}
                  </select>
                ) : (
                  <input
                    type="text"
                    placeholder={t("chat.customModelPlaceholder")}
                    value={customModel}
                    onChange={(e) => setCustomModel(e.target.value)}
                    className="input py-1 text-xs w-44"
                  />
                )}
                <button
                  type="button"
                  onClick={() => setUseCustomModel(!useCustomModel)}
                  className="text-[11px] text-accent underline ml-1"
                >
                  {t(useCustomModel ? "chat.pickListed" : "chat.customId")}
                </button>
                {modelsSource && (
                  <span
                    className={`chip !py-0.5 text-[10px] ${
                      modelsSource === "live"
                        ? "bg-accent/20 text-accent border-accent/30"
                        : "bg-muted/20 text-muted border-line"
                    }`}
                    title={modelsNote || t(modelsSource === "live" ? "chat.liveCatalog" : "chat.staticFallback")}
                  >
                    {modelsSource}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => void handleRefreshModels()}
                  className="iconbtn text-muted hover:text-fg ml-0.5"
                  title={t("chat.refreshModels")}
                  disabled={modelsQuery.isFetching || reasoningQuery.isFetching}
                >
                  <RefreshCw
                    size={12}
                    className={modelsQuery.isFetching || reasoningQuery.isFetching ? "animate-spin" : ""}
                  />
                </button>
              </div>

              {/* Reasoning Picker */}
              {(reasoningLevels.length > 0 || useCustomReasoning) && (
                <div className="flex items-center gap-1.5 text-xs">
                  <span className="text-muted">{t("chat.reasoningColon")}</span>
                  {!useCustomReasoning ? (
                    <select
                      value={selectedReasoning}
                      onChange={(e) => setSelectedReasoning(e.target.value)}
                      className="input py-1 text-xs"
                    >
                      <option value="">{t("chat.defaultOption")}</option>
                      {reasoningLevels.map((lvl) => (
                        <option key={lvl} value={lvl}>
                          {lvl}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      placeholder={t("chat.customReasoningPlaceholder")}
                      value={customReasoning}
                      onChange={(e) => setCustomReasoning(e.target.value)}
                      className="input py-1 text-xs w-28"
                    />
                  )}
                  <button
                    type="button"
                    onClick={() => setUseCustomReasoning(!useCustomReasoning)}
                    className="text-[11px] text-accent underline ml-1"
                  >
                    {t(useCustomReasoning ? "chat.pickListed" : "chat.custom")}
                  </button>
                </div>
              )}
            </div>

            {selectedSessionId && (
              <div className="text-xs text-muted flex items-center gap-2">
                <span>{t("botChat.session", { id: selectedSessionId })}</span>
              </div>
            )}
          </div>

          {/* Messages View */}
          <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-4">
            {messages.length === 0 && !streamingText && (
              <div className="flex h-full flex-col items-center justify-center text-center text-muted">
                <Bot size={40} className="mb-2 text-line" />
                <div className="text-sm font-medium">{t("botChat.ready", { name: currentHarness?.display_name || t("chat.agent") })}</div>
                <div className="text-xs text-muted max-w-sm mt-1">
                  {t("botChat.readyAbout")}
                </div>
              </div>
            )}

            {messages.map((m) => (
              <div
                key={m.id}
                className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
              >
                <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted">
                  <span className="font-semibold uppercase">{m.role}</span>
                  <span>{new Date(m.created_at).toLocaleTimeString()}</span>
                  {m.usage && typeof m.usage.total_tokens === "number" && (
                    <span>{t("chat.tokens", { n: m.usage.total_tokens })}</span>
                  )}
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
                value={inputPrompt}
                onChange={(e) => setInputPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                placeholder={t("botChat.placeholder")}
                rows={2}
                disabled={isSending}
                className="input flex-1 resize-none text-xs leading-relaxed"
              />
              <div className="flex flex-col gap-1.5 justify-end">
                {isSending ? (
                  <button
                    onClick={handleStop}
                    className="btn bg-bad hover:bg-bad/80 text-white flex items-center gap-1 px-3 py-2 text-xs"
                    title={t("botChat.stopGeneration")}
                  >
                    <Square size={14} /> {t("botChat.stop")}
                  </button>
                ) : (
                  <button
                    onClick={() => void handleSend()}
                    disabled={!inputPrompt.trim()}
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

      {/* Settings Drawer / Dialog */}
      {settingsOpen && currentHarness && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-md rounded-xl border border-line bg-panel p-5 shadow-xl">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <h3 className="font-semibold text-fg">
                {t("chat.settingsTitle", { name: currentHarness.display_name })}
              </h3>
              <button
                onClick={() => setSettingsOpen(false)}
                className="text-muted hover:text-fg"
              >
                <X size={16} />
              </button>
            </div>

            <div className="space-y-4 py-4 text-xs">
              <div>
                <label className="block text-muted font-medium mb-1">{t("chat.binaryPath")}</label>
                <input
                  type="text"
                  value={drawerPath}
                  onChange={(e) => setDrawerPath(e.target.value)}
                  placeholder="/usr/local/bin/agy"
                  className="input w-full text-xs"
                />
                <span className="text-[11px] text-muted">
                  {t("chat.binaryPathHint", { path: currentHarness.path || t("chat.notFound") })}
                </span>
              </div>

              <div>
                <label className="block text-muted font-medium mb-1">{t("chat.defaultModel")}</label>
                <input
                  type="text"
                  value={drawerModel}
                  onChange={(e) => setDrawerModel(e.target.value)}
                  placeholder="gemini-3.8-flash-low"
                  className="input w-full text-xs"
                />
              </div>

              <div>
                <label className="block text-muted font-medium mb-1">{t("chat.extraArgs")}</label>
                <input
                  type="text"
                  value={drawerArgs}
                  onChange={(e) => setDrawerArgs(e.target.value)}
                  placeholder="--dangerously-skip-permissions"
                  className="input w-full text-xs"
                />
                <span className="text-[11px] text-muted">
                  {t("chat.extraArgsHint")}
                </span>
              </div>

              <div className="flex items-center gap-2 pt-1">
                <input
                  type="checkbox"
                  id="harness-enabled-chk"
                  checked={drawerEnabled}
                  onChange={(e) => setDrawerEnabled(e.target.checked)}
                  className="rounded border-line"
                />
                <label htmlFor="harness-enabled-chk" className="cursor-pointer select-none">
                  {t("chat.enableHarness")}
                </label>
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button
                type="button"
                onClick={() => setSettingsOpen(false)}
                className="btn border border-line text-xs"
              >
                {t("bots.cancel")}
              </button>
              <button
                type="button"
                onClick={() => void saveSettings()}
                disabled={savingSettings}
                className="btn btn-primary text-xs"
              >
                {t(savingSettings ? "schedules.saving" : "chat.saveSettings")}
              </button>
            </div>
          </div>
        </div>
      )}
    </Page>
  );
}

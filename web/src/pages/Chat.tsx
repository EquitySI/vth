import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Menu, Plus, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { botsList } from "../api/bots";
import { schedulesList } from "../api/schedules";
import {
  chatHarnessesList,
  chatModels,
  chatReasoning,
  chatSearch,
  chatSendArgv,
  chatSessionDelete,
  chatSessionShow,
  chatSessionsList,
} from "../api/commands";
import { Composer, HarnessPill, ModelPill, ReasoningPill } from "../components/chat/Composer";
import { isReady, pickHarness, readStoredHarness, storeHarness } from "../components/chat/harness";
import { HarnessPanel } from "../components/chat/HarnessPanel";
import { SessionList } from "../components/chat/SessionList";
import { Transcript } from "../components/chat/Transcript";
import { useChatTurn } from "../components/chat/useChatTurn";
import { Page } from "../components/Layout";
import { useI18n } from "../lib/i18n";
import { formatDateTime } from "../screens/shared/format";
import { EvalDeltaCard } from "../components/evals/EvalDeltaCard";

/** The line above the messages of a session a schedule opened (Spec 16 section 18.24): "Run of <schedule name>,
 * <created_at>", the name from `bots schedules list` (the id while the schedule is deleted), linking to the schedule. */
function ScheduledLine({ session }: { session: { bot_id: string | null; schedule_id: string | null; created_at: string } }) {
  const bot = session.bot_id;
  const id = session.schedule_id;
  const list = useQuery({
    queryKey: ["schedules", "list", bot],
    queryFn: () => schedulesList({ bot: bot ?? undefined }),
    enabled: Boolean(bot && id),
    staleTime: 30_000,
  });
  if (!bot || !id) return null;
  const name = list.data?.items.find((item) => item.id === id)?.name ?? id;
  return (
    <div data-testid="scheduled-line" className="border-b border-line bg-panel2 px-3 py-1.5 text-xs text-muted md:px-4">
      <Link className="text-accent hover:underline" to={`/bots/schedules?schedule=${encodeURIComponent(bot)}/${encodeURIComponent(id)}`}>
        {`Run of ${name}, ${formatDateTime(session.created_at)} UTC`}
      </Link>
    </div>
  );
}

export function Chat() {
  const { t, locale } = useI18n();
  const qc = useQueryClient();
  // `/chat?session=<id>` opens that session: it is how the link of a run reaches its chat (D-129).
  const [address] = useSearchParams();
  const addressed = address.get("session");

  const botsQuery = useQuery({ queryKey: ["bots"], queryFn: () => botsList(), staleTime: 30_000 });
  const bots = botsQuery.data?.items ?? [];
  const otherEnabledBots = bots.filter((b) => b.id !== "father" && b.enabled).sort((a, b) => a.name.localeCompare(b.name));
  const [selectedBot, setSelectedBot] = useState("father");

  const harnessesQuery = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const harnesses = harnessesQuery.data ?? [];
  const [chosenHarness, setChosenHarness] = useState<string | null>(null);
  const harness = harnesses.some((h) => h.name === chosenHarness) ? chosenHarness : pickHarness(harnesses, readStoredHarness());
  const currentHarness = harnesses.find((h) => h.name === harness);
  const harnessReady = currentHarness !== undefined && isReady(currentHarness);

  const modelsQuery = useQuery({
    queryKey: ["chat-models", harness],
    queryFn: () => chatModels(harness as string),
    enabled: harnessReady,
    staleTime: 60_000,
  });
  const models = modelsQuery.data?.items ?? [];
  const [modelChoice, setModelChoice] = useState("");
  const [customModel, setCustomModel] = useState<string | null>(null);
  const selectedModel = models.some((m) => m.id === modelChoice) ? modelChoice : (models.find((m) => m.is_default) ?? models[0])?.id ?? "";

  const reasoningQuery = useQuery({
    queryKey: ["chat-reasoning", harness, selectedModel],
    queryFn: () => chatReasoning(harness as string, selectedModel || undefined),
    enabled: harnessReady,
    staleTime: 60_000,
  });
  const listedLevels = models.find((m) => m.id === selectedModel)?.reasoning_levels ?? [];
  const reasoningLevels = listedLevels.length > 0 ? listedLevels : reasoningQuery.data?.items ?? [];
  const [selectedReasoning, setSelectedReasoning] = useState("");

  const refreshModels = async () => {
    if (!harness) return;
    try {
      qc.setQueryData(["chat-models", harness], await chatModels(harness, true));
      qc.setQueryData(["chat-reasoning", harness, selectedModel], await chatReasoning(harness, selectedModel || undefined, true));
    } catch (e) {
      console.error("Refresh failed:", e);
    }
  };

  const sessionsQuery = useQuery({ queryKey: ["chat-sessions"], queryFn: () => chatSessionsList(100), staleTime: 5_000 });
  const sessions = sessionsQuery.data ?? [];
  const [sessionId, setSessionId] = useState<string | null>(addressed);
  const sessionRef = useRef<string | null>(addressed);
  sessionRef.current = sessionId;
  useEffect(() => {
    if (addressed && addressed !== sessionRef.current) {
      sessionRef.current = addressed;
      clear();
      setSessionId(addressed);
    }
    // `clear` comes from the hook below and is stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [addressed]);
  const [searchQuery, setSearchQuery] = useState("");
  const searchQueryResult = useQuery({
    queryKey: ["chat-search", searchQuery],
    queryFn: () => chatSearch(searchQuery),
    enabled: searchQuery.trim().length > 1,
  });
  const detailQuery = useQuery({
    queryKey: ["chat-session", sessionId],
    queryFn: () => chatSessionShow(sessionId as string),
    enabled: Boolean(sessionId),
  });
  const sessionDetail = detailQuery.data;
  useEffect(() => {
    if (sessionDetail?.session?.reasoning) setSelectedReasoning(sessionDetail.session.reasoning);
  }, [sessionDetail]);

  const { turn, busy, send, stop, clear } = useChatTurn({
    onSession: (id) => {
      if (!sessionRef.current) setSessionId(id);
    },
    onSettled: async (id) => {
      await qc.invalidateQueries({ queryKey: ["chat-sessions"] });
      if (id) await qc.invalidateQueries({ queryKey: ["chat-session", id] });
    },
  });

  const [input, setInput] = useState("");
  const [panelOpen, setPanelOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const openSession = (id: string | null) => {
    clear();
    setSessionId(id);
    setDrawerOpen(false);
  };

  const newSession = () => {
    openSession(null);
    setSelectedBot("father");
    setInput("");
  };

  const deleteSession = async (id: string) => {
    await chatSessionDelete(id);
    if (sessionId === id) openSession(null);
    await qc.invalidateQueries({ queryKey: ["chat-sessions"] });
  };

  const sendText = (text: string) => {
    if (!text.trim() || !harness || busy) return;
    storeHarness(harness);
    const isNew = !sessionRef.current;
    const model = customModel !== null ? customModel.trim() : selectedModel || currentHarness?.default_model;
    void send(
      text,
      chatSendArgv({
        sessionId: sessionRef.current,
        prompt: text,
        harness,
        model,
        reasoning: selectedReasoning,
        isNew,
        bot: isNew && selectedBot ? selectedBot : undefined,
      }),
    );
  };

  const lastFailure = currentHarness?.last_turn && !currentHarness.last_turn.ok ? currentHarness.last_turn : null;
  const hint = !harness ? (
    <span className="text-warn">
      {t("chat.noReadyHarness")}{" "}
      <button type="button" className="text-accent underline" onClick={() => setPanelOpen(true)}>
        {t("chat.openHarnesses")}
      </button>
    </span>
  ) : lastFailure && currentHarness ? (
    <span className="text-warn">
      {t("chat.lastFailedHint", {
        name: currentHarness.display_name,
        at: new Date(lastFailure.at).toLocaleString(locale),
        reason: lastFailure.message ?? lastFailure.code ?? t("chat.unknownReason"),
      })}{" "}
      <button type="button" className="text-accent underline" onClick={() => setPanelOpen(true)}>
        {t("chat.openHarnesses")}
      </button>
    </span>
  ) : null;

  const searching = searchQuery.trim().length > 0;
  const hits = searchQueryResult.data ?? [];
  const list = (
    <SessionList
      sessions={sessions}
      selectedId={sessionId}
      onSelect={openSession}
      onDelete={deleteSession}
      empty={t("chat.noSessions")}
      header={
        <>
          <button type="button" className="btn btn-primary flex w-full items-center justify-center gap-2" onClick={newSession}>
            <Plus size={16} /> {t("chat.newSession")}
          </button>
          <div className="relative mt-2.5">
            <Search size={14} className="absolute left-2.5 top-2.5 text-muted" />
            <input
              type="text"
              aria-label={t("chat.search")}
              placeholder={t("chat.search")}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="input w-full !pl-8 text-xs"
            />
            {searchQuery && (
              <button type="button" className="absolute right-2 top-2 text-muted hover:text-fg" onClick={() => setSearchQuery("")} aria-label={t("chat.clearSearch")}>
                <X size={12} />
              </button>
            )}
          </div>
        </>
      }
      override={
        searching ? (
          <div className="space-y-1">
            <div className="px-2 py-1 text-xs font-semibold text-muted">{t("chat.searchMatches")}</div>
            {hits.map((hit) => (
              <button
                type="button"
                key={hit.message_id}
                onClick={() => {
                  openSession(hit.session_id);
                  setSearchQuery("");
                }}
                className="block w-full rounded-lg p-2 text-left text-xs hover:bg-hover"
              >
                <span className="block truncate font-medium text-fg">{hit.session_title}</span>
                <span className="mt-0.5 line-clamp-2 block text-muted">{hit.content}</span>
              </button>
            ))}
            {hits.length === 0 && <div className="p-3 text-center text-xs text-muted">{t("chat.noMatches")}</div>}
          </div>
        ) : undefined
      }
      detail={(s) => (
        <>
          <span>{s.harness}</span>
          <span>·</span>
          <span>{t("botChat.msgs", { n: s.message_count })}</span>
        </>
      )}
      chips={(s) => {
        if (!s.bot_id) return null;
        const botName = bots.find((b) => b.id === s.bot_id)?.name ?? t("chat.deletedBot");
        return (
          <Link
            to={`/bots/${s.bot_id}?tab=chat&session=${s.id}`}
            onClick={(e) => e.stopPropagation()}
            className="chip shrink-0 !py-0 text-[10px] text-accent hover:underline"
            title={t("chat.openWorkspace", { name: botName })}
          >
            {botName}
          </Link>
        );
      }}
    />
  );

  return (
    <Page title={t("chat.title")}>
      <div className="flex h-[calc(100dvh-140px)] min-h-[420px] gap-4 overflow-hidden">
        <aside className="hidden w-72 shrink-0 flex-col rounded-xl border border-line bg-panel md:flex" data-testid="chat-sessions-rail">
          {list}
        </aside>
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
            <span className="text-muted">{t("chat.botColon")}</span>
            <select
              aria-label={t("chat.bot")}
              value={selectedBot}
              onChange={(e) => setSelectedBot(e.target.value)}
              disabled={Boolean(sessionId)}
              className="input !w-auto !py-1 text-xs font-medium"
            >
              <option value="father">{t("bots.chiefOfStaff")}</option>
              {otherEnabledBots.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
              <option value="">{t("chat.noBot")}</option>
            </select>
            <button type="button" className="btn btn-sm ml-auto text-xs" onClick={() => setPanelOpen(true)}>
              {t("chat.harnesses")}
            </button>
            {sessionId && <span className="hidden text-muted md:inline">{t("botChat.session", { id: sessionId })}</span>}
          </div>

          {sessionId && sessionDetail?.session?.schedule_id ? <ScheduledLine session={sessionDetail.session} /> : null}

          <Transcript
            messages={sessionId ? sessionDetail?.messages ?? [] : []}
            turn={turn}
            onRetry={turn ? () => sendText(turn.prompt) : undefined}
            after={(m) => (m.role === "assistant" ? <EvalDeltaCard sessionId={sessionId} messageId={m.id} /> : null)}
            empty={
              <div className="flex h-full flex-col items-center justify-center text-center text-muted">
                <Bot size={40} className="mb-2 text-line" />
                <div className="text-sm font-medium">{t("botChat.ready", { name: currentHarness?.display_name || t("chat.agent") })}</div>
                <div className="mt-1 max-w-sm text-xs text-muted">{t("botChat.readyAbout")}</div>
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
            cannotSend={!harness}
            label={t("chat.prompt")}
            placeholder={t("botChat.placeholder")}
            hint={hint}
            pills={
              <>
                <HarnessPill
                  items={harnesses}
                  value={harness}
                  onChange={(name) => {
                    setChosenHarness(name);
                    setModelChoice("");
                    setCustomModel(null);
                  }}
                />
                <ModelPill
                  models={models}
                  value={selectedModel}
                  onChange={setModelChoice}
                  custom={customModel}
                  onCustom={setCustomModel}
                  source={modelsQuery.data?.source}
                  note={modelsQuery.data?.note}
                  refreshing={modelsQuery.isFetching || reasoningQuery.isFetching}
                  onRefresh={() => void refreshModels()}
                />
                <ReasoningPill levels={reasoningLevels} value={selectedReasoning} onChange={setSelectedReasoning} />
              </>
            }
          />
        </section>
      </div>
      {panelOpen && (
        <HarnessPanel
          harnesses={harnesses}
          selected={harness}
          onSelect={(name) => {
            setChosenHarness(name);
            setModelChoice("");
            setCustomModel(null);
            setPanelOpen(false);
          }}
          onClose={() => setPanelOpen(false)}
        />
      )}
    </Page>
  );
}

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot as BotIcon, Settings, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { botsList } from "../../api/bots";
import { errorText } from "../../api/cli";
import { chatHarnessesList } from "../../api/commands";
import { sendDockTurn, sessionDetail, sessionHome, sessionNew, sessionRenew, sessionsOfBot } from "../../api/dock";
import type { DockMessage, DockState } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";
import { BotAvatar } from "../bots/BotAvatar";
import { Composer } from "../chat/Composer";
import { isReady } from "../chat/harness";
import { Transcript } from "../chat/Transcript";
import { useChatTurn } from "../chat/useChatTurn";
import { BotConfigDialog } from "./BotConfigDialog";
import { ContextCard } from "./ContextCard";
import { DockToolbar } from "./DockToolbar";
import { SessionPicker } from "./SessionPicker";
import { CHIEF_ID, DOCK_MAX_WIDTH, DOCK_MIN_WIDTH } from "./useDockState";
import type { PageContext } from "./usePageContext";

export interface BotDockProps {
  state: DockState;
  patch: (change: Partial<DockState> | ((s: DockState) => Partial<DockState>)) => void;
  page: PageContext;
  /** The bot whose turn runs in this dock, or null; the nav shows a dot for it. */
  onBusyChange: (botId: string | null) => void;
}

/** The right-hand panel of every page: one bot, its Home and other sessions, and the page as context. */
export function BotDock({ state, patch, page, onBusyChange }: BotDockProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [input, setInput] = useState("");
  const [configOpen, setConfigOpen] = useState(false);
  const [notice, setNotice] = useState<{ kind: "error" | "info"; text: string } | null>(null);

  const bots = useQuery({ queryKey: ["bots"], queryFn: () => botsList(), staleTime: 30_000 });
  const chosen = bots.data?.items.find((b) => b.id === state.bot);
  const bot = chosen ?? bots.data?.items.find((b) => b.id === CHIEF_ID);
  const botId = bot?.id ?? state.bot;
  const enabled = bot?.enabled ?? true;
  const botName = botId === CHIEF_ID ? t("bots.chiefOfStaff") : (bot?.name ?? botId);

  const home = useQuery({ queryKey: ["chat-home", botId], queryFn: () => sessionHome(botId), enabled: state.open && enabled, staleTime: 30_000 });
  const homeId = home.data?.session.id ?? null;
  const sessions = useQuery({ queryKey: ["chat-sessions", botId], queryFn: () => sessionsOfBot(botId), enabled: state.open && enabled, staleTime: 5_000 });
  const known = sessions.data ?? [];
  const stored = state.sessionByBot[botId];
  const activeId = stored && (stored === homeId || known.some((s) => s.id === stored)) ? stored : homeId;
  const detail = useQuery({ queryKey: ["chat-session", activeId], queryFn: () => sessionDetail(activeId as string), enabled: state.open && Boolean(activeId) });
  const session = detail.data?.session ?? known.find((s) => s.id === activeId) ?? (home.data && home.data.session.id === activeId ? home.data.session : null);
  const harnesses = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 10_000 });
  const current = harnesses.data?.find((h) => h.name === session?.harness);
  const harnessReady = !harnesses.data || !session || (current !== undefined && isReady(current));

  const turnSession = useRef<string | null>(null);
  turnSession.current = activeId;
  const { turn, busy, send, stop, clear } = useChatTurn({
    onSettled: async (id) => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["chat-sessions"] }),
        qc.invalidateQueries({ queryKey: ["chat-session", id ?? turnSession.current] }),
      ]);
    },
  });
  useEffect(() => {
    onBusyChange(busy ? botId : null);
  }, [busy, botId, onBusyChange]);
  // Another bot or session shows another transcript: drop the turn of the one before.
  const shown = `${botId}/${activeId}`;
  const lastShown = useRef(shown);
  useEffect(() => {
    if (lastShown.current === shown) return;
    lastShown.current = shown;
    clear();
    setNotice(null);
  }, [shown, clear]);

  const choose = useCallback(
    (id: string) => patch((s) => ({ sessionByBot: { ...s.sessionByBot, [botId]: id } })),
    [botId, patch],
  );

  const contextUrl = state.sendContext ? page.contextUrl : null;
  const sendText = (text: string) => {
    if (!text.trim() || !activeId || busy || !enabled) return;
    setNotice(null);
    void sendDockTurn(send, activeId, text, contextUrl);
  };

  const newSession = async () => {
    try {
      setNotice(null);
      const created = await sessionNew(botId);
      choose(created.id);
      await qc.invalidateQueries({ queryKey: ["chat-sessions"] });
    } catch (e) {
      setNotice({ kind: "error", text: errorText(e) });
    }
  };

  const renew = async () => {
    if (!homeId || !window.confirm(t("dock.renewConfirm", { name: botName }))) return;
    try {
      setNotice(null);
      await sessionRenew(botId, homeId);
      patch((s) => {
        const { [botId]: _gone, ...rest } = s.sessionByBot;
        void _gone;
        return { sessionByBot: rest };
      });
      clear();
      await Promise.all([qc.invalidateQueries({ queryKey: ["chat-home", botId] }), qc.invalidateQueries({ queryKey: ["chat-sessions"] })]);
    } catch (e) {
      setNotice({ kind: "error", text: errorText(e) });
      await qc.invalidateQueries({ queryKey: ["chat-home", botId] });
    }
  };

  const startResize = (down: React.PointerEvent) => {
    down.preventDefault();
    const startX = down.clientX;
    const startWidth = state.width;
    const move = (e: PointerEvent) => patch({ width: startWidth + (startX - e.clientX) });
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  if (!state.open) {
    return (
      <button type="button" className="btn fixed bottom-4 right-4 z-30 flex items-center gap-2 shadow-lg" onClick={() => patch({ open: true })}>
        <BotIcon size={14} /> {t("dock.open")}
      </button>
    );
  }

  const target = session?.harness ?? bot?.harness.name ?? null;
  const contextLine = !state.sendContext
    ? t("dock.contextOff")
    : page.contextUrl
      ? t("dock.contextLine", { url: page.url })
      : t("dock.contextNone");
  const messages = detail.data?.messages ?? [];

  return (
    <aside
      aria-label={t("dock.title")}
      data-testid="bot-dock"
      style={{ ["--dock-w" as string]: `${state.width}px` }}
      className="relative flex h-full w-[var(--dock-w)] shrink-0 flex-col border-l border-line bg-panel max-[899px]:fixed max-[899px]:inset-0 max-[899px]:z-40 max-[899px]:!w-full"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-valuemin={DOCK_MIN_WIDTH}
        aria-valuemax={DOCK_MAX_WIDTH}
        aria-valuenow={state.width}
        aria-label={t("dock.resize")}
        onPointerDown={startResize}
        className="absolute left-0 top-0 z-10 h-full w-1 cursor-col-resize hover:bg-accent/40 max-[899px]:hidden"
      />
      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
        <BotAvatar bot={bot ?? { id: botId }} size={26} />
        <div className="min-w-0 truncate font-semibold" title={botName}>{botName}</div>
        <SessionPicker sessions={known} homeId={homeId} value={activeId} onChange={choose} disabled={busy} />
        <button type="button" className="iconbtn" aria-label={t("dock.settings")} title={t("dock.settings")} onClick={() => setConfigOpen(true)} disabled={!bot}>
          <Settings size={14} />
        </button>
        <button type="button" className="iconbtn" aria-label={t("dock.close")} title={t("dock.close")} onClick={() => patch({ open: false })}>
          <X size={14} />
        </button>
      </div>

      <DockToolbar
        session={session}
        homeId={homeId}
        busy={busy}
        onNewSession={() => void newSession()}
        onRenew={() => void renew()}
        onChanged={(reset) => setNotice(reset ? { kind: "info", text: t("dock.harnessReset") } : null)}
        onError={(text) => setNotice({ kind: "error", text })}
      />
      {notice && (
        <div role={notice.kind === "error" ? "alert" : "status"} className={`border-b border-line px-3 py-1.5 text-[11px] ${notice.kind === "error" ? "text-bad" : "text-warn"}`}>
          {notice.text}
        </div>
      )}

      <Transcript
        messages={messages}
        turn={turn}
        onRetry={turn ? () => sendText(turn.prompt) : undefined}
        loading={detail.isLoading || home.isLoading ? <div className="text-xs text-muted">{t("botChat.loadingMessages")}</div> : undefined}
        after={(m) => {
          const context = m.role === "user" ? (m as DockMessage).context : null;
          return context ? <ContextCard context={context} /> : null;
        }}
        empty={
          <div className="flex h-full flex-col items-center justify-center text-center text-muted">
            <BotIcon size={32} className="mb-2 text-line" />
            <div className="text-sm font-medium">{enabled ? t("botChat.ready", { name: botName }) : t("botChat.disabled")}</div>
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
        disabled={!enabled}
        cannotSend={!activeId || !harnessReady}
        label={t("dock.prompt")}
        placeholder={t("dock.placeholder")}
        hint={
          <div className="space-y-1">
            {!harnessReady && <div className="text-warn">{t("dock.harnessNotReady", { name: session?.harness ?? "" })}</div>}
            <div className="flex flex-wrap items-center justify-between gap-2 text-muted">
              <span className="min-w-0 break-all" data-testid="dock-context-line">
                {contextLine}
                {state.sendContext && page.contextUrl && target ? ` · ${t("dock.sentTo", { harness: target })}` : ""}
              </span>
              <label className="flex shrink-0 cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  role="switch"
                  aria-label={t("dock.sendContext")}
                  checked={state.sendContext}
                  onChange={(e) => patch({ sendContext: e.target.checked })}
                />
                {t("dock.sendContext")}
              </label>
            </div>
          </div>
        }
      />
      {configOpen && bot && <BotConfigDialog key={bot.id} bot={bot} onClose={() => setConfigOpen(false)} />}
    </aside>
  );
}

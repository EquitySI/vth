import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { botsList } from "../../api/bots";
import type { DockState } from "../../api/dock-types";
import { Button, UpdatingMark } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";
import { createDockApi } from "../../screens/dock/client";
import { DockView } from "../../screens/dock/DockView";
import { useDock } from "../../screens/dock/useDock";
import { useClock } from "../../screens/schedules/useClock";
import { NowProvider } from "../../screens/shared/clock";
import { BotConfigDialog } from "../bots/BotConfigDialog";
import { DOCK_MAX_WIDTH, DOCK_MIN_WIDTH } from "./useDockState";
import type { PageContext } from "./usePageContext";

export interface BotDockProps {
  state: DockState;
  patch: (change: Partial<DockState> | ((s: DockState) => Partial<DockState>)) => void;
  page: PageContext;
  /** The bot whose turn runs in this dock, or null; the nav shows a dot for it. */
  onBusyChange: (botId: string | null) => void;
}

const nowIso = (): string => new Date().toISOString();

/** The right-hand panel of every page (S-25): one bot, its Home and other sessions, and the page as context. The design's
 * panel over the dock's commands; the width, the sheet below 900 px and what is kept in `vt-dock` are the workspace's. */
export function BotDock({ state, patch, page, onBusyChange }: BotDockProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const onChat = useLocation().pathname === "/chat";
  const clock = useClock();
  const api = useMemo(createDockApi, []);
  const [configOpen, setConfigOpen] = useState(false);
  const stored = state.sessionByBot[state.bot] ?? null;
  const dock = useDock(
    api,
    { open: state.open, bot: state.bot, stored, sendContext: state.sendContext, page: page.contextUrl },
    {
      onSession: (bot, id) =>
        patch((current) => {
          const { [bot]: _gone, ...rest } = current.sessionByBot;
          void _gone;
          return { sessionByBot: id === null ? rest : { ...rest, [bot]: id } };
        }),
      confirmRenew: (name) => window.confirm(t("dock.renewConfirm", { name })),
    },
    nowIso,
  );
  const { busyBot } = dock;
  useEffect(() => onBusyChange(busyBot), [busyBot, onBusyChange]);
  // The settings popup edits the bot it was opened for; the list is read only when it opens.
  const bots = useQuery({ queryKey: ["bots"], queryFn: () => botsList(), staleTime: 30_000, enabled: configOpen });
  const configured = bots.data?.items.find((bot) => bot.id === dock.bot) ?? null;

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
    const open = () => patch({ open: true });
    // Below 900 px the button is a small round one on Chat, at the right edge under the chat's header, where Chat reserves a gutter
    // for it (pages/Chat.tsx), so it never covers a message. On any other page it is not drawn there: the top bar has the Bot Dock
    // button, so no page has a floating button over its text. Elsewhere, and in a wide window, it is at the bottom right as before.
    return onChat ? (
      <div className="fixed bottom-4 right-4 z-30 max-[899px]:bottom-auto max-[899px]:right-2 max-[899px]:top-24">
        <span className="flex max-[899px]:hidden">
          <Button icon="bot" label={t("dock.open")} variant="secondary" onPress={open} />
        </span>
        <span className="hidden max-[899px]:flex">
          <Button icon="bot" iconOnly label={t("dock.open")} variant="secondary" onPress={open} />
        </span>
      </div>
    ) : (
      <div className="fixed bottom-4 right-4 z-30 max-[899px]:hidden">
        <Button icon="bot" label={t("dock.open")} variant="secondary" onPress={open} />
      </div>
    );
  }

  return (
    <NowProvider now={clock}>
      <div
        data-testid="bot-dock"
        style={{ ["--dock-w" as string]: `${state.width}px` }}
        className="relative flex h-full w-[var(--dock-w)] shrink-0 flex-col border-l border-line max-[899px]:fixed max-[899px]:inset-0 max-[899px]:z-40 max-[899px]:!w-full"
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
        <UpdatingMark />
        <DockView
          state={dock.state}
          draft={dock.draft}
          onDraft={dock.setDraft}
          onSend={dock.send}
          onSendAgain={dock.sendAgain}
          onStop={dock.stop}
          onClose={() => patch({ open: false })}
          onSendContext={(on) => patch({ sendContext: on })}
          onSession={dock.chooseSession}
          onNewSession={dock.newSession}
          onRenew={dock.renew}
          onNavigate={navigate}
          onSettings={() => setConfigOpen(true)}
          engine={dock.engine}
          onEngine={dock.setEngine}
          reasoning={dock.reasoning}
          onReasoning={dock.setReasoning}
          harnesses={dock.harnesses}
          serverName={dock.serverName}
          seconds={dock.seconds}
          receipts={dock.receipts}
          notice={dock.notice}
        />
        {configOpen && configured ? <BotConfigDialog key={configured.id} bot={configured} onClose={() => setConfigOpen(false)} /> : null}
      </div>
    </NowProvider>
  );
}

import { useEffect, useEffectEvent, useMemo, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import type { DockState } from "../../api/dock-types";
import { UpdatingMark } from "../../design/primitives";
import { createDockApi } from "../../screens/dock/client";
import { DockView } from "../../screens/dock/DockView";
import { useDock } from "../../screens/dock/useDock";
import { useClock } from "../../screens/schedules/useClock";
import { NowProvider } from "../../screens/shared/clock";
import { onDockAsk } from "./dockAsk";
import { onHomeRenewed } from "./homeRenewed";
import type { PageContext } from "./usePageContext";

export interface BotDockProps {
  state: DockState;
  patch: (change: Partial<DockState> | ((s: DockState) => Partial<DockState>)) => void;
  page: PageContext;
  /** The bot whose turn runs in this dock, or null; the top bar's toggle shows a spinner for it. */
  onBusyChange: (botId: string | null) => void;
  /** The dock fills the body beside the sidebar; Restore gives the page back. */
  maximized?: boolean | undefined;
  /** Maximize and Restore; left out where the dock is a sheet over the page. */
  onMaximize?: (() => void) | undefined;
}

const nowIso = (): string => new Date().toISOString();

/** The Agent Dock (S-25): one agent, its Home and other sessions, and the page as context. The hook runs while the shell is
 * mounted, so a turn keeps streaming while the dock is closed and the top bar's toggle says so; it returns the panel the
 * workspace draws in its body, or null while the dock is closed. The frame (the edge, the sheet below 900 px, Maximize and
 * the focus) is the workspace's. The header's settings open the agent's page (`/agents/<id>`). */
export function useBotDock({ state, patch, page, onBusyChange, maximized = false, onMaximize }: BotDockProps): ReactNode {
  const navigate = useNavigate();
  const clock = useClock();
  const api = useMemo(createDockApi, []);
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
    },
    nowIso,
  );
  const { busyBot, setDraft } = dock;
  // "Ask now" of a page: the dock opens on that agent with the prompt in its composer.
  useEffect(
    () =>
      onDockAsk(({ bot, draft }) => {
        patch({ open: true, bot });
        setDraft(draft);
      }),
    [patch, setDraft],
  );
  // A Home renewed on the page beside it. A hidden dock needs no word of it: it reads when it is shown.
  const renewed = useEffectEvent(dock.homeRenewed);
  useEffect(() => (state.open ? onHomeRenewed((bot) => renewed(bot)) : undefined), [state.open]);
  useEffect(() => onBusyChange(busyBot), [busyBot, onBusyChange]);

  if (!state.open) {
    return null;
  }
  return (
    <NowProvider now={clock}>
      <div data-testid="bot-dock" data-mode={maximized ? "maximized" : onMaximize ? "beside" : "sheet"} className="flex h-full min-h-0 flex-col">
        <UpdatingMark />
        <DockView
          state={dock.state}
          draft={dock.draft}
          onDraft={dock.setDraft}
          onSend={dock.send}
          onSendAgain={dock.sendAgain}
          onStop={dock.stop}
          onClose={() => patch({ open: false })}
          maximized={maximized}
          onMaximize={onMaximize}
          onSendContext={(on) => patch({ sendContext: on })}
          onSession={dock.chooseSession}
          onNewSession={dock.newSession}
          onUpload={dock.upload}
          onDefaultHarness={dock.useAsDefault}
          sent={dock.sent}
          onNavigate={navigate}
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
      </div>
    </NowProvider>
  );
}

/** The dock's panel on its own, for a page or a test that draws it outside the workspace. */
export function BotDock(props: BotDockProps) {
  return <>{useBotDock(props)}</>;
}

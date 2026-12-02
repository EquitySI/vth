import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { botsList } from "../../api/bots";
import type { BotInfo } from "../../api/bots-types";
import { sessionsForBots } from "../../api/dock";
import type { DockSession } from "../../api/dock-types";
import { useI18n } from "../../lib/i18n";
import { BotAvatar } from "../bots/BotAvatar";
import { NewBotFromTemplateDialog } from "./NewBotFromTemplateDialog";
import { CHIEF_ID } from "./useDockState";

/** The chief first, then the others by name. */
export function orderBots(bots: BotInfo[]): BotInfo[] {
  const chief = bots.filter((b) => b.id === CHIEF_ID || b.kind === "father");
  const others = bots.filter((b) => !chief.includes(b)).sort((a, b) => a.name.localeCompare(b.name));
  return [...chief, ...others];
}

/** The title of the newest session of each bot. */
export function newestTitles(sessions: DockSession[]): Map<string, string> {
  const newest = new Map<string, DockSession>();
  for (const s of sessions) {
    if (!s.bot_id) continue;
    const seen = newest.get(s.bot_id);
    if (!seen || s.updated_at > seen.updated_at) newest.set(s.bot_id, s);
  }
  return new Map([...newest].map(([bot, s]) => [bot, s.title]));
}

export interface DockNavBotsProps {
  slim: boolean;
  /** The bot the dock shows, marked in the list. */
  active: string | null;
  /** The bot whose turn this tab is running; it gets a dot, and no other row can be opened meanwhile. */
  busyBot: string | null;
  onOpen: (botId: string) => void;
}

/** The "Bots" section of the left nav: a click opens the dock on that bot. */
export function DockNavBots({ slim, active, busyBot, onOpen }: DockNavBotsProps) {
  const { t } = useI18n();
  const bots = useQuery({ queryKey: ["bots"], queryFn: () => botsList(), staleTime: 30_000 });
  const sessions = useQuery({ queryKey: ["chat-sessions", "all"], queryFn: () => sessionsForBots(100), staleTime: 5_000 });
  const titles = newestTitles(sessions.data ?? []);
  const items = orderBots(bots.data?.items ?? []);
  const [creating, setCreating] = useState(false);
  if (items.length === 0) return null;
  return (
    <div className="mt-3 border-t border-line pt-2" data-testid="dock-nav-bots">
      {!slim && <div className="mb-1 px-2.5 text-[11px] font-medium uppercase text-muted">{t("dock.navBots")}</div>}
      {items.map((bot) => {
        const label = bot.id === CHIEF_ID ? t("bots.chiefOfStaff") : bot.name;
        const isBusy = busyBot === bot.id;
        const locked = busyBot !== null && !isBusy;
        return (
          <button
            key={bot.id}
            type="button"
            title={label}
            aria-label={label}
            aria-current={active === bot.id ? "true" : undefined}
            disabled={locked}
            onClick={() => onOpen(bot.id)}
            className={`mb-0.5 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left ${slim ? "justify-center" : ""} ${
              active === bot.id ? "bg-accent-bg text-fg" : "text-muted hover:bg-hover hover:text-fg"
            } ${bot.enabled ? "" : "opacity-50"} disabled:cursor-not-allowed disabled:opacity-40`}
          >
            <BotAvatar bot={bot} size={22} />
            {!slim && (
              <span className="min-w-0 flex-1">
                <span className="block truncate text-fg">{label}</span>
                <span className="block truncate text-[10px] text-muted">{bot.enabled ? (titles.get(bot.id) ?? t("dock.noSessionsYet")) : t("dock.disabled")}</span>
              </span>
            )}
            {isBusy && <i className="inline-block h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" role="status" aria-label={t("dock.turnRunning")} />}
          </button>
        );
      })}
      <button
        type="button"
        title={t("tpl.newFromTemplate")}
        aria-label={t("tpl.newFromTemplate")}
        onClick={() => setCreating(true)}
        className={`mb-0.5 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-muted hover:bg-hover hover:text-fg ${slim ? "justify-center" : ""}`}
      >
        <Plus size={16} className="shrink-0" />
        {!slim && <span className="truncate">{t("tpl.newFromTemplate")}</span>}
      </button>
      {creating && <NewBotFromTemplateDialog onClose={() => setCreating(false)} onCreated={onOpen} />}
    </div>
  );
}

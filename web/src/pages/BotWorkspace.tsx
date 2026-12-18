import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { BotConfigDialog } from "../components/bots/BotConfigDialog";
import { UpdatingMark } from "../design/primitives";
import { BotDetail } from "../screens/bot-detail/BotDetail";
import { botPlaceOf } from "../screens/bot-detail/botDetail";
import { currentAddress } from "../screens/bot-detail/legacy";
import { appChanged, botsChanged } from "../screens/bots/changed";
import { createBotsApi, setEnabled } from "../screens/bots/client";
import { createSchedulesApi } from "../screens/schedules/client";
import { useClock } from "../screens/schedules/useClock";
import { NowProvider } from "../screens/shared/clock";

/** The bot is read again this often while its page is open, with no mark (Spec 16 section 17.6). */
export const BOT_REREAD_MS = 15_000;

const nowIso = (): string => new Date().toISOString();

/** The bot workspace (S-22, `/agents/:id`): the design's page over `bots show`, `bots profile show`, the memory and files
 * commands and the bot's runs (`bots schedules board --bot ID --range 7d`). The tab, the open memory file and the open
 * folder live in the address (`?tab=`, `&file=`, `&folder=`). A chat of the bot opens in Chat, `/chat?session=<id>`, and a bot
 * with no chat yet in `/chat?bot=<id>`. Settings is the dock's dialog (one dialog for both). */
export function BotWorkspace() {
  const { id = "" } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const clock = useClock();
  const api = useMemo(() => appChanged(createBotsApi(), queryClient), [queryClient]);
  const schedules = useMemo(() => createSchedulesApi(), []);
  const query = useMemo(() => new URLSearchParams(location.search), [location.search]);
  const place = useMemo(() => botPlaceOf(query), [query]);

  const enable = useCallback(
    async (botId: string, enabled: boolean) => {
      const bot = await setEnabled(botId, enabled);
      botsChanged(queryClient);
      return bot;
    },
    [queryClient],
  );
  const legacy = currentAddress(id, query);
  if (legacy !== null) {
    return <Navigate to={legacy} replace />;
  }

  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <BotDetail
        key={id}
        api={api}
        schedules={schedules}
        now={nowIso}
        navigate={navigate}
        id={id}
        place={place}
        onEnable={enable}
        refreshMs={BOT_REREAD_MS}
        renderSettings={({ bot, tab, onClose }) => <BotConfigDialog key={bot.id} bot={bot} initialTab={tab} onClose={onClose} />}
      />
    </NowProvider>
  );
}

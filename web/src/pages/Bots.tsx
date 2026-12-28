import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useBotsAdmin } from "../components/bots/BotsAdmin";
import { UpdatingMark, useDevice } from "../design/primitives";
import { Agents } from "../screens/bots/Agents";
import { AppAgents } from "../screens/bots/AppAgents";
import { botsChanged } from "../screens/bots/changed";
import { useClock } from "../screens/schedules/useClock";
import { NowProvider } from "../screens/shared/clock";

/** The agents are read again this often while the list is open, with no mark (Spec 16 section 17.6). */
export const BOTS_REREAD_MS = 15_000;

const nowIso = (): string => new Date().toISOString();

/** Agents (S-21, `/agents`): the PC's table over `bots list` and `departments list`, whose row menu has Delete and whose
 * departments have Edit and Delete, beside New department (Spec 31 section 10.3); below 1024 px the design's cards.
 * `/agents?new=1`, which the sidebar's New agent opens, asks for the dialog once the list has loaded and drops the key
 * when it is closed. */
export function Bots() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const clock = useClock();
  const { platform } = useDevice();
  const [params, setParams] = useSearchParams();
  const askNew = params.get("new") === "1";
  // An agent deleted, or a department made, edited or removed, is one more version: the list reads again.
  const [version, setVersion] = useState(0);
  const changed = useCallback(() => {
    botsChanged(queryClient);
    setVersion((current) => current + 1);
  }, [queryClient]);
  const { manage, dialogs } = useBotsAdmin(changed);

  const onNewClosed = useCallback(() => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("new");
        return next;
      },
      { replace: true },
    );
  }, [setParams]);

  const list = <Agents now={nowIso} navigate={navigate} askNew={askNew} onNewClosed={onNewClosed} refreshMs={BOTS_REREAD_MS} manage={manage} version={version} />;
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      {platform === "pc" ? list : <AppAgents list={list} />}
      {dialogs}
    </NowProvider>
  );
}

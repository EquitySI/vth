import { useCallback, useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { createBotsApi } from "../screens/bots/client";
import { Bots as BotsScreen } from "../screens/bots/Bots";
import { appChanged } from "../screens/bots/changed";
import { useClock } from "../screens/schedules/useClock";
import { NowProvider } from "../screens/shared/clock";
import { useQueryClient } from "@tanstack/react-query";

/** The bots are read again this often while the list is open, with no mark (Spec 16 section 17.6). */
export const BOTS_REREAD_MS = 15_000;

const nowIso = (): string => new Date().toISOString();

/** Bots (S-21, `/bots`): the design's list over `bots list` and `departments list`, by department, with New bot as the
 * dialog of Spec 39 section 8.2 (no id is asked). `/bots?new=1`, which the sidebar's New bot opens, asks for the dialog
 * once the list has loaded and drops the key when it is closed. */
export function Bots() {
  const queryClient = useQueryClient();
  const api = useMemo(() => appChanged(createBotsApi(), queryClient), [queryClient]);
  const navigate = useNavigate();
  const clock = useClock();
  const [params, setParams] = useSearchParams();
  const askNew = params.get("new") === "1";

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

  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <BotsScreen api={api} now={nowIso} navigate={navigate} askNew={askNew} onNewClosed={onNewClosed} refreshMs={BOTS_REREAD_MS} />
    </NowProvider>
  );
}

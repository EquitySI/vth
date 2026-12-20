import { useDevice } from "./device";
import { HintButton } from "./hint";
import { Icon } from "./icons";
import { useMainBlocked } from "./mainlink";
import css from "./mainonly.module.css";

// "Runs on the main only" (UX-10): one quiet line in a page's header for the places that never move to a worker (live
// trading, accounts, connectors, schedules). Pointing at it, focusing it or tapping it says why. No control: there is
// nothing to place. While the main does not answer it says that nothing can be done here.

export const MAIN_ONLY_WHY =
  "Live trading, accounts, keys, schedules and paper never move to a worker, because the order journal and the daily caps belong to one machine.";

/** What the live and account pages say while the main does not answer (UX-10 W4). */
export const MAIN_ONLY_SILENT = "Nothing can be done here while the main does not answer: no halt, no order, no account change";

export function MainOnlyNote() {
  const platform = useDevice().platform;
  const blocked = useMainBlocked();
  // The PC's header only: the phone and the tablet keep their own pages as they are.
  if (platform === "app") {
    return null;
  }
  return (
    <HintButton lines={blocked ? [MAIN_ONLY_SILENT, MAIN_ONLY_WHY] : [MAIN_ONLY_WHY]} className={css.note}>
      <Icon name={blocked ? "lock" : "info"} size={14} />
      <span>{blocked ? "Runs on the main only: nothing can be done now" : "Runs on the main only"}</span>
    </HintButton>
  );
}

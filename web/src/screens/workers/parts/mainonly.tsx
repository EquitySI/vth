import { useDevice } from "../../../design/primitives/device";
import { HintButton } from "../../../design/primitives/hint";
import { Icon } from "../../../design/primitives/icons";
import css from "./mainonly.module.css";

// "Runs on the main only" (UX-10): one quiet line in a page's header for the places that never move to a worker (live
// trading, accounts, connectors, schedules). Pointing at it, focusing it or tapping it says why. No control: there is
// nothing to place.

export const MAIN_ONLY_WHY =
  "Live trading, accounts, keys, schedules and paper never move to a worker, because the order journal and the daily caps belong to one machine.";

export function MainOnlyNote() {
  // The PC's header only: the phone and the tablet keep their own pages as they are.
  if (useDevice().platform === "app") {
    return null;
  }
  return (
    <HintButton lines={[MAIN_ONLY_WHY]} className={css.note}>
      <Icon name="info" size={14} />
      <span>Runs on the main only</span>
    </HintButton>
  );
}

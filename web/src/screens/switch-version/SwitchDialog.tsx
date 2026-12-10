import { useReducer, useRef, useState } from "react";
import { apiError } from "../../design/contract/common";
import type { AssignPreview, AssignTarget, StrategiesApi } from "../../design/contract/strategies";
import { toErrorView, useResource } from "../shared/resource";
import { canConfirm, initialSwitchUi, switchReducer } from "./screen";
import { SwitchView } from "./SwitchView";

// The container of S-42, over the account detail or a strategy's `runs` view: it asks for the preview, which
// changes nothing, and sends the confirm with that preview's own id, once.

/** The two calls the dialog makes: the preview and its confirm. It sends no order, cancel, halt or resume. */
export type SwitchApi = Pick<StrategiesApi, "assignPreview" | "assignConfirm">;

export interface SwitchDialogProps {
  api: SwitchApi;
  /** "<connector>:<account>". */
  accountKey: string;
  /** The `assign` value of the address: "NAME@V", "rollback" or "none". */
  target: AssignTarget;
  onClose: () => void;
  /** After a confirmed switch, with the preview whose `confirmed` is set: reload what shows the version. */
  onSwitched: (preview: AssignPreview) => void;
  /** The caller knows the account is halted: the dialog says that nothing is sent until it is resumed. */
  // GAP: `vt.strategies.assign.v1` does not say that the account is halted, so the caller passes it.
  halted?: boolean | undefined;
}

function Switch({ api, accountKey, target, onClose, onSwitched, halted, onAgain }: SwitchDialogProps & { onAgain: () => void }) {
  const [ui, dispatch] = useReducer(switchReducer, undefined, initialSwitchUi);
  // The preview has no time of its own to show.
  const preview = useResource((signal) => api.assignPreview(accountKey, target, signal), { now: () => "" });
  // One preview, one confirm: set on the first press and never cleared, since a second press, a fast double click
  // and a key held down all arrive before the page has drawn "Switching...". A new preview is a new dialog.
  const sent = useRef(false);

  const confirm = () => {
    const shown = preview.state.data;
    if (sent.current || preview.state.status !== "full" || preview.state.stale || !shown || !canConfirm(shown, ui, accountKey, target)) {
      return;
    }
    sent.current = true;
    dispatch({ type: "confirm" });
    api.assignConfirm(accountKey, target, shown.preview_id).then(
      (answer) => {
        // Only an answer that says it was recorded, for this preview, is a switch.
        if (answer.confirmed === null || answer.preview_id !== shown.preview_id) {
          dispatch({
            type: "failed",
            error: apiError("ERROR", "The PC did not say that the switch was recorded.", { command: "strategies assign" }).view,
          });
          return;
        }
        dispatch({ type: "confirmed", preview: answer });
        onSwitched(answer);
      },
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <SwitchView
      accountKey={accountKey}
      target={target}
      preview={preview.state}
      ui={ui}
      halted={halted}
      onType={(value) => dispatch({ type: "typed", value })}
      onConfirm={confirm}
      onPreviewAgain={onAgain}
      onMoreOrders={() => dispatch({ type: "moreOrders" })}
      onClose={onClose}
    />
  );
}

export function SwitchDialog(props: SwitchDialogProps) {
  // Another preview is a new question: it counts here, and the key below mounts the dialog anew, so the old preview,
  // its id, what was typed and how the confirm ended are gone before the new answer arrives.
  const [round, setRound] = useState(0);
  // Another account or target is another question too: nothing typed or ended carries over.
  return <Switch key={`${props.accountKey} ${props.target} ${round}`} {...props} onAgain={() => setRound((count) => count + 1)} />;
}

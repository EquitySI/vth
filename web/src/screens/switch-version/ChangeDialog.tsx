import { useEffect, useReducer, useRef, useState } from "react";
import type { SlotChoice } from "../../api/liveSlot";
import type { AssignPreview } from "../../design/contract/strategies";
import { toErrorView, useResource } from "../shared/resource";
import { ChangeView } from "./ChangeView";
import { assignChoice, changeReducer, choosable, initialChange, type ChangeStep, type RunAccount } from "./run";
import type { RunSlotClient } from "./runClient";
import { ORDERS_PAGE } from "./screen";

// The container of the change flow: it reads what the picker lists for the source and the words typed, keeps the pick
// (a later search may not list it), previews the change on the review step and confirms that preview's id.

export interface ChangeDialogProps {
  api: RunSlotClient;
  account: RunAccount;
  now: () => string;
  /** Why a portfolio cannot be chosen, in the words of `live slot`. */
  laterReason: string | null;
  onClose: () => void;
  /** After a confirmed assign: reload what shows the slot. */
  onAssigned: (preview: AssignPreview) => void;
}

const NOTHING = Promise.resolve(null);

function Change({ api, account, now, laterReason, onClose, onAssigned }: ChangeDialogProps) {
  const [ui, dispatch] = useReducer(changeReducer, undefined, () => initialChange());
  const [picked, setPicked] = useState<SlotChoice | null>(null);
  const [shownOrders, setShownOrders] = useState(ORDERS_PAGE);
  const source = ui.source === "strategy" ? "strategy" : "alpha";
  const choices = useResource((signal) => api.choices(account.key, source, ui.query, signal), { now, isEmpty: (list) => list.length === 0 });
  const { retry, refresh } = choices;
  // The review previews the pick; any other step asks for nothing.
  const ref = ui.step === "review" && picked && choosable(picked) ? picked.assign : null;
  const chosen = picked ? assignChoice(ui, picked, account) : undefined;
  const preview = useResource<AssignPreview | null>((signal) => (ref ? api.preview(account.key, ref, signal, chosen) : NOTHING), { now });

  // Another source is another list; a word typed narrows the one shown without clearing it.
  const first = useRef(true);
  const shownSource = useRef(ui.source);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (shownSource.current !== ui.source) {
      shownSource.current = ui.source;
      retry();
    } else {
      refresh();
    }
  }, [ui.source, ui.query, retry, refresh]);

  const { retry: retryPreview } = preview;
  useEffect(() => {
    if (ref) {
      retryPreview();
    }
  }, [ref, retryPreview]);

  const assign = () => {
    const found = preview.state.data;
    if (!picked?.assign || !found) {
      return;
    }
    dispatch({ type: "assign" });
    return api.confirm(account.key, picked.assign, found.preview_id, chosen).then(
      (done) => {
        dispatch({ type: "assigned", preview: done });
        onAssigned(done);
      },
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <ChangeView
      account={account}
      choices={choices.state}
      preview={preview.state}
      laterReason={laterReason}
      picked={picked}
      ui={ui}
      shownOrders={shownOrders}
      onSource={(next) => {
        setPicked(null);
        dispatch({ type: "source", source: next });
      }}
      onQuery={(value) => dispatch({ type: "query", value })}
      onPick={(name) => {
        setPicked(choices.state.data?.find((choice) => choice.name === name) ?? null);
        dispatch({ type: "pick", name });
      }}
      onSymbolQuery={(value) => dispatch({ type: "symbolQuery", value })}
      onSymbol={(symbol) => dispatch({ type: "symbol", symbol })}
      onMode={(mode) => dispatch({ type: "mode", mode })}
      onType={(value) => dispatch({ type: "typed", value })}
      onGo={(step: ChangeStep) => dispatch({ type: "go", step })}
      onAssign={assign}
      onAgain={() => {
        dispatch({ type: "again" });
        retryPreview();
      }}
      onRetryChoices={retry}
      onRetryPreview={retryPreview}
      onMoreOrders={() => setShownOrders((count) => count + ORDERS_PAGE)}
      onClose={onClose}
    />
  );
}

export function ChangeDialog(props: ChangeDialogProps) {
  // Another account is another question: nothing chosen carries over.
  return <Change key={props.account.key} {...props} />;
}

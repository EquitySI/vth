import { useCallback, useMemo, useReducer, useRef, useState, type ReactNode } from "react";
import type { LiveApi } from "../../api/live";
import type { LiveAccount } from "../../design/contract/overview";
import { IDLE_HALT, haltReducer, isHaltOpen, type HaltModel } from "./haltModel";
import { Notice } from "../../design/primitives";
import { HaltSheet } from "./HaltSheet";
import { toErrorView } from "../shared/resource";

// The one halt of the app (Spec 16 section 18.19, D-111): the Feed, Live and the account open the same sheet, and the sheet
// sends `connectors halt` once for each confirmation. A press while the call is on its way sends nothing, and a halt
// that fails leaves the account as it was and shows the CLI's message.

export interface HaltControls {
  model: HaltModel;
  ask: (key: string) => void;
  cancel: () => void;
  confirm: () => void;
  /** The accounts halted from this device since the screen opened: their rows say Halted before the next read. */
  halted: ReadonlySet<string>;
  /** The account halted last from here, until its notice is dismissed. */
  last: string | null;
  dismiss: () => void;
  /** The sheet, while it is asking, sending or showing a failure; the account is the row it is about. */
  sheet: (account: LiveAccount | null) => ReactNode;
}

export interface HaltOptions {
  onHalted?: ((key: string, at: string | null) => void) | undefined;
  /** Where the account is, when more than one computer is paired: the question names it. */
  computer?: string | undefined;
}

export function useHalt(api: Pick<LiveApi, "halt"> | null, { onHalted, computer }: HaltOptions = {}): HaltControls {
  const [model, dispatch] = useReducer(haltReducer, IDLE_HALT);
  const [halted, setHalted] = useState<ReadonlySet<string>>(() => new Set());
  const [last, setLast] = useState<string | null>(null);
  // Two presses can come before the first one has drawn "Halting...": the ref is what makes the second send nothing.
  const sending = useRef(false);

  const confirm = useCallback(() => {
    if (sending.current || !model.key || (model.phase !== "asking" && model.phase !== "failed")) {
      return;
    }
    const { key } = model;
    if (api === null) {
      // No PC is paired: nothing can be sent, and the sheet says so.
      dispatch({ type: "send" });
      dispatch({ type: "failed", error: { code: "NOT_PAIRED", message: "Not paired with a PC.", problems: [], retryable: false, command: null } });
      return;
    }
    sending.current = true;
    dispatch({ type: "send" });
    api.halt(key).then(
      (answer) => {
        sending.current = false;
        setHalted((earlier) => new Set(earlier).add(key));
        setLast(key);
        onHalted?.(key, answer.updated_at);
        dispatch({ type: "done" });
      },
      (error: unknown) => {
        sending.current = false;
        dispatch({ type: "failed", error: toErrorView(error) });
      },
    );
  }, [api, onHalted, model]);

  const ask = useCallback((key: string) => dispatch({ type: "ask", key }), []);
  const cancel = useCallback(() => dispatch({ type: "cancel" }), []);
  const dismiss = useCallback(() => setLast(null), []);

  return useMemo(
    () => ({
      model,
      ask,
      cancel,
      confirm,
      halted,
      last,
      dismiss,
      sheet: (account) => (isHaltOpen(model) ? <HaltSheet model={model} account={account} computer={computer} onCancel={cancel} onConfirm={confirm} /> : null),
    }),
    [model, ask, cancel, confirm, halted, last, dismiss, computer],
  );
}

/** Where an account is resumed: never from a phone or a tablet. */
export const RESUME = "Resume in the account, on the PC";

/** The line that says which account was halted from here. */
export function HaltedNotice({ halt }: { halt: Pick<HaltControls, "last" | "dismiss"> }) {
  return halt.last === null ? null : (
    <Notice tone="warning" title={`${halt.last} is halted`} action={{ label: "Dismiss", onPress: halt.dismiss }}>
      {`New orders on it are refused. Its open orders stay on the book. ${RESUME}.`}
    </Notice>
  );
}

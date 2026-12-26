import { createContext, useCallback, useContext, useMemo, useReducer, useRef, useState, type ReactNode } from "react";
import type { LiveApi } from "../../api/live";
import type { LiveAccount } from "../../design/contract/overview";
import { IDLE_HALT, haltReducer, isHaltOpen, type HaltModel } from "../overview/haltModel";
import { HaltSheet } from "../overview/HaltSheet";
import { toErrorView } from "../shared/resource";

// The one halt of the app (Spec 16 section 18.19, D-111): Home, Live and the account open the same sheet, and the sheet
// sends `connectors halt` once for each confirmation. A press while the call is on its way sends nothing, and a halt
// that fails leaves the account as it was and shows the CLI's message.

export interface HaltControls {
  model: HaltModel;
  ask: (key: string) => void;
  cancel: () => void;
  confirm: () => void;
  /** The accounts halted from this device since the screen opened: their rows say Halted before the next read. */
  halted: ReadonlySet<string>;
  /** The sheet, while it is asking, sending or showing a failure; the account is the row it is about. */
  sheet: (account: LiveAccount | null) => ReactNode;
}

export function useHalt(api: Pick<LiveApi, "halt"> | null, onHalted?: (key: string, at: string | null) => void): HaltControls {
  const [model, dispatch] = useReducer(haltReducer, IDLE_HALT);
  const [halted, setHalted] = useState<ReadonlySet<string>>(() => new Set());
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

  return useMemo(
    () => ({
      model,
      ask,
      cancel,
      confirm,
      halted,
      sheet: (account) => (isHaltOpen(model) ? <HaltSheet model={model} account={account} onCancel={cancel} onConfirm={confirm} /> : null),
    }),
    [model, ask, cancel, confirm, halted],
  );
}

const HaltContext = createContext<HaltControls | null>(null);

/** Gives a screen that draws its own accounts (Home) the halt of its route. */
export function HaltProvider({ value, children }: { value: HaltControls; children: ReactNode }) {
  return <HaltContext.Provider value={value}>{children}</HaltContext.Provider>;
}

/** The halt of the route, or null where there is none: no row offers Halt then. */
export function useHaltControls(): HaltControls | null {
  return useContext(HaltContext);
}

/** The account as a row says it: halted from here is halted. */
export function withHalted<T extends Pick<LiveAccount, "key" | "status">>(account: T, halted: ReadonlySet<string>): T {
  return halted.has(account.key) && account.status !== "halted" ? { ...account, status: "halted" } : account;
}

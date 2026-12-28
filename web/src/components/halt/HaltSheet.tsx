import { useEffect, useReducer, useRef, useState } from "react";
import { accountDetailApi, haltApi } from "../../api/connectors";
import type { ErrorView } from "../../design/contract/common";
import type { AccountHead, Environment } from "../../design/contract/connectors";
import { toErrorView } from "../../screens/shared/resource";
import { haltReducer, type HaltModel } from "./haltModel";
import { HaltSheetView, type HaltedAccount } from "./HaltSheetView";

// The Halt sheet every screen reuses: the top bar, Home, Live and the account detail. It asks "Halt KEY? New orders stop
// until someone resumes it on the PC.", sends `["connectors", "halt", KEY]` once per confirmation, says "Halting..." while
// that runs and ignores a second press, then reports the answer. It never resumes: that stays at the PC (D-111).

export interface HaltSheetProps {
  /** The account's key, `<connector>:<account>`. */
  account: string;
  /** The sheet is finished: with the account as the PC answered it (halted), or `null` when the person left without halting. */
  onDone: (answer: AccountHead | null) => void;
  /** The PC refused or could not be reached; the sheet stays open with the reason and its Try again. */
  onError?: ((error: ErrorView) => void) | undefined;
  /** The account's mode when the caller knows it; left out, the sheet reads it from the PC. */
  environment?: Environment | undefined;
  /** "NAME@V" that runs on the account and stops with it, when the caller knows it. */
  version?: string | null | undefined;
  /** How many orders are open on the account, when the caller read them. */
  openOrders?: number | null | undefined;
  /** The call that halts; the app's own unless a test gives another. */
  halt?: ((key: string) => Promise<AccountHead>) | undefined;
}

export function HaltSheet({ account: key, onDone, onError, environment, version, openOrders, halt = haltApi.halt }: HaltSheetProps) {
  const [model, dispatch] = useReducer(haltReducer, { phase: "asking", key, error: null } satisfies HaltModel);
  const [known, setKnown] = useState<HaltedAccount | null>(environment ? { environment, status: "ready" } : null);
  // A press is taken once: the handler of the render a second press lands in still holds the same state.
  const sending = useRef(false);

  useEffect(() => {
    if (environment) {
      return undefined;
    }
    let alive = true;
    accountDetailApi.head(key).then(
      (head) => alive && setKnown({ environment: head.environment, status: head.status }),
      () => undefined,
    );
    return () => {
      alive = false;
    };
  }, [key, environment]);

  const confirm = () => {
    if (sending.current || (model.phase !== "asking" && model.phase !== "failed")) {
      return;
    }
    sending.current = true;
    dispatch({ type: "send" });
    halt(key).then(
      (answer) => {
        sending.current = false;
        dispatch({ type: "done" });
        onDone(answer);
      },
      (error: unknown) => {
        sending.current = false;
        const view = toErrorView(error);
        dispatch({ type: "failed", error: view });
        onError?.(view);
      },
    );
  };

  const cancel = () => {
    if (sending.current) {
      return;
    }
    dispatch({ type: "cancel" });
    onDone(null);
  };

  return <HaltSheetView model={model} account={known} version={version} openOrders={openOrders} onCancel={cancel} onConfirm={confirm} />;
}

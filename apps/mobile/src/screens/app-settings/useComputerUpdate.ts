import { useEffect, useRef, useState } from "react";
import type { Transport } from "../../api/transport";
import type { UpdateFlow } from "../../design/contract/settings";
import { checkPcUpdate, describePcUpdateError, installPcUpdate } from "../../features/settings/updateControl";
import { canInstall } from "./update";

// The update of one computer (Spec 30 section 6.10.10): a check when it is asked for, and an install after its question. One of
// them at a time, and each sent once. The hook belongs to one computer for its whole life, so what one computer found is
// never installed on another.

export interface ComputerUpdate {
  flow: UpdateFlow;
  /** The question before an install is open. */
  asking: boolean;
  onCheck: () => void;
  onAskInstall: () => void;
  onCloseDialog: () => void;
  onInstall: () => void;
}

export function useComputerUpdate(transport: Transport | null): ComputerUpdate {
  const [flow, setFlow] = useState<UpdateFlow>({ step: "idle" });
  const [asking, setAsking] = useState(false);
  const busy = useRef(false);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  /** Runs one step to its end; a second press while it runs does nothing. */
  const run = (work: () => Promise<UpdateFlow>, failed: (error: unknown) => UpdateFlow) => {
    if (busy.current) {
      return;
    }
    busy.current = true;
    work()
      .catch(failed)
      .then((next) => {
        busy.current = false;
        if (here.current) {
          setFlow(next);
        }
      });
  };

  return {
    flow,
    asking,
    onCheck: () => {
      if (transport && !busy.current) {
        setFlow({ step: "checking" });
        run(
          async () => ({ step: "checked", info: await checkPcUpdate(transport) }),
          (error) => ({ step: "check-failed", failure: describePcUpdateError(error) }),
        );
      }
    },
    onAskInstall: () => setAsking(flow.step === "checked" && canInstall(flow.info)),
    onCloseDialog: () => setAsking(false),
    onInstall: () => {
      setAsking(false);
      if (transport && !busy.current && flow.step === "checked" && canInstall(flow.info)) {
        const { info } = flow;
        setFlow({ step: "installing", info, progress: null });
        run(
          async () => ({
            step: "ended",
            result: await installPcUpdate(transport, (progress) => {
              if (here.current) {
                setFlow({ step: "installing", info, progress });
              }
            }),
          }),
          (error) => ({ step: "install-failed", failure: describePcUpdateError(error) }),
        );
      }
    },
  };
}

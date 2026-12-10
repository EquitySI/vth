import { useEffect, useState } from "react";
import { accountHalted } from "./client";
import { SwitchDialog, type SwitchDialogProps } from "./SwitchDialog";

/** The switch dialog where the caller does not hold the account: it reads `connectors accounts` for whether the account is
 * halted, which only changes a sentence of the dialog, and never delays the preview. */
export function SwitchHost(props: Omit<SwitchDialogProps, "halted">) {
  const { accountKey } = props;
  const [halted, setHalted] = useState<boolean | undefined>(undefined);
  useEffect(() => {
    const controller = new AbortController();
    accountHalted(accountKey, controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) {
          setHalted(value);
        }
      },
      () => undefined,
    );
    return () => controller.abort();
  }, [accountKey]);
  return <SwitchDialog {...props} halted={halted} />;
}

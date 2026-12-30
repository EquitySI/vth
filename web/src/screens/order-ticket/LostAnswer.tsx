import type { ReactNode } from "react";
import type { ErrorView } from "../../design/contract/common";
import { Notice, Stack, Text } from "../../design/primitives";
import { Reason } from "./reason";

/** The words of a cancel without a definite answer, on the ticket and on the Orders page. */
export const CANCEL_UNKNOWN = { title: "The result of the cancel is not known", text: "The order may still be open at the venue." };

export interface LostAnswerProps {
  title: string;
  /** What may have happened, and what to look at first. */
  text: string;
  error: ErrorView;
  action?: { label: string; onPress: () => void };
  children?: ReactNode;
}

/** A send or a cancel without a definite answer (`isRefusal`): a warning that never says "refused", with the code and what
 * the service wrote under it. `NETWORK` is the page's own code: its message is one of the browser. */
export function LostAnswer({ title, text, error, action, children }: LostAnswerProps) {
  return (
    <Notice tone="warning" title={title} action={action}>
      <Stack gap={1}>
        <Text>{text}</Text>
        {children}
        <Text size="sm" variant="mono" verbatim>{error.code}</Text>
        {error.code === "NETWORK" ? null : <Text size="sm" tone="muted"><Reason text={error.message} /></Text>}
      </Stack>
    </Notice>
  );
}

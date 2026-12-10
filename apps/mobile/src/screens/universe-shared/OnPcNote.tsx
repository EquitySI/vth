import type { ReactNode } from "react";
import { Notice } from "../../design/primitives";

/** What the phone and the tablet leave to the PC (Spec 16 section 12.2): it says so and names what is there. */
export function OnPcNote({ children }: { children: ReactNode }) {
  return (
    <Notice tone="info" title="Open this on the PC">
      {children}
    </Notice>
  );
}

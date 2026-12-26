import { Fragment, type ReactElement, type ReactNode } from "react";
import { useConnection } from "../../connection/provider";

// A screen shows one computer. After a switch every page starts anew at the same address, so the place stays and nothing the
// other computer answered is drawn, asked again or sent any more. The pages about this device and its computers go on: they
// are where the switch is made.

const OF_THE_DEVICE = /^(\(tabs\)|pair|settings|computers)(\/|$)/;

function PerComputer({ children }: { children: ReactNode }) {
  const { computer, pairing } = useConnection();
  return <Fragment key={`${computer} ${pairing?.deviceId}`}>{children}</Fragment>;
}

/** The `screenLayout` of a navigator. */
export function ofOneComputer({ route, children }: { route: { name: string }; children: ReactElement }): ReactElement {
  return OF_THE_DEVICE.test(route.name) ? children : <PerComputer>{children}</PerComputer>;
}

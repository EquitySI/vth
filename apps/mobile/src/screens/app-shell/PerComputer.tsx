import { Fragment, type ReactElement, type ReactNode } from "react";
import { useIsFocused } from "expo-router";
import { InFrontContext } from "../../design/primitives/window";
import { useConnection } from "../../connection/provider";
import { ComputerOfPage, LostHalts } from "../trading-shared/useHalt";
import { useComputers } from "./computers";

// A screen shows one computer. After a switch every page starts anew at the same address, so the place stays and nothing the
// other computer answered is drawn, asked again or sent any more. The pages about this device and its computers go on: they
// are where the switch is made. One thing outlives its page: a halt that failed after it was gone is said over every page.

const OF_THE_DEVICE = /^(\(tabs\)|pair|settings|computers)(\/|$)/;

function PerComputer({ children }: { children: ReactNode }) {
  const { computer, pairing } = useConnection();
  const { state } = useComputers();
  return (
    <Fragment key={`${computer} ${pairing?.deviceId}`}>
      <ComputerOfPage value={state.data?.find((row) => row.id === computer)?.name ?? "the computer"}>{children}</ComputerOfPage>
    </Fragment>
  );
}

/** A page under another one stays mounted, and shows no window of its own. */
function Page({ children }: { children: ReactNode }) {
  return <InFrontContext.Provider value={useIsFocused()}>{children}</InFrontContext.Provider>;
}

/** The `screenLayout` of a navigator. */
export function ofOneComputer({ route, children }: { route: { name: string }; children: ReactElement }): ReactElement {
  if (route.name === "(tabs)") {
    // Its own pages say it, under the shell.
    return children;
  }
  return (
    <Page>
      <LostHalts />
      {OF_THE_DEVICE.test(route.name) ? children : <PerComputer>{children}</PerComputer>}
    </Page>
  );
}

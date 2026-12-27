import type { ReactNode } from "react";
import { DeviceProvider, ListDetail, PaneHint, PaneProvider, useDevice, type Device, type IconName } from "../../design/primitives";

// The app's list and what is open in it. A tablet in landscape has the two side by side; a phone and, but for the agents, a
// tablet held upright show one at a time, so what is open replaces the list. Turning the tablet keeps both as they are.

export interface BesideListProps {
  list: ReactNode;
  detail?: ReactNode | undefined;
  /** What stands beside the list before anything is chosen; the address is the list's then, so upright the list is shown. */
  first?: ReactNode | undefined;
  /** What stands beside the list while nothing is open: what a tap on a row does. */
  hint: { icon: IconName; title: string; text: string };
  /** From which width the two stand side by side: a tablet held upright has them for the agents. */
  from?: BesideFrom | undefined;
}

export type BesideFrom = "tablet" | "tabletWide";

/** Whether the list and its detail are drawn side by side: the detail has no way back of its own then. */
export function useBeside(from: BesideFrom = "tabletWide"): boolean {
  const { widthClass } = useDevice();
  return widthClass === "tabletWide" || widthClass === from;
}

const PANE: Device = { platform: "app", widthClass: "phone" };

export function BesideList({ list, detail, first, hint, from }: BesideListProps) {
  const beside = useBeside(from);
  const device = useDevice();
  // The same tree in every width, so that turning the device keeps what is in it. Beside the list the pane is as narrow as a
  // phone: what is in it lays itself out so.
  const pane = (open: ReactNode) => (open ? <PaneProvider focused={!beside}>{open}</PaneProvider> : undefined);
  return (
    <ListDetail
      widthClass={beside ? "tabletWide" : "phone"}
      list={<DeviceProvider value={beside ? PANE : device}>{list}</DeviceProvider>}
      detailLabel="Details"
      detail={pane(detail)}
      first={pane(first)}
      placeholder={
        <PaneHint icon={hint.icon} title={hint.title}>
          {hint.text}
        </PaneHint>
      }
    />
  );
}

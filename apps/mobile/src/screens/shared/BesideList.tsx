import type { ReactNode } from "react";
import { DeviceProvider, ListDetail, PaneHint, PaneProvider, useDevice, type Device, type IconName } from "../../design/primitives";

// The app's list and what is open in it. A tablet in landscape has the two side by side; a phone and a tablet held upright
// show one at a time, so what is open replaces the list.

export interface BesideListProps {
  list: ReactNode;
  detail?: ReactNode | undefined;
  /** What stands beside the list while nothing is open: what a tap on a row does. */
  hint: { icon: IconName; title: string; text: string };
}

/** Whether the list and its detail are drawn side by side: the detail has no way back of its own then. */
export function useBeside(): boolean {
  return useDevice().widthClass === "tabletWide";
}

const PANE: Device = { platform: "app", widthClass: "phone" };

export function BesideList({ list, detail, hint }: BesideListProps) {
  if (!useBeside()) {
    return <>{detail ?? list}</>;
  }
  return (
    <ListDetail
      widthClass="tabletWide"
      // The pane is as narrow as a phone: what is in it lays itself out so.
      list={<DeviceProvider value={PANE}>{list}</DeviceProvider>}
      detailLabel="Details"
      detail={detail ? <PaneProvider focused={false}>{detail}</PaneProvider> : undefined}
      placeholder={
        <PaneHint icon={hint.icon} title={hint.title}>
          {hint.text}
        </PaneHint>
      }
    />
  );
}

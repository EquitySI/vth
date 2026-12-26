import { useState, type ReactNode } from "react";
import type { PlaceId } from "../../design/contract/appPrefs";
import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import { AppShell, useViewportWidth, widthClassOf } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { ConnectionNotice, type Link } from "./ConnectionNotice";
import { MoreSheet } from "./MoreSheet";
import { APP_PLACES, appPlaceOf, splitPlaces, usePlaceName, type AppPlaceDef } from "./places";

// The app shell (Spec 16 section 15): the places in the person's own order, in a bottom bar with More on a phone and in a
// side rail on a tablet; the computer the app is on under every place's title; the connection banner; and More, where the
// places are put in order. The order is this device's preference (`useAppPrefs`).

/** The word and dot of the line under a large title. */
const HOST_STATE = {
  checking: { word: "Connecting", tone: "warning" },
  connected: { word: "Connected", tone: "success" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: { word: "Unreachable", tone: "danger" },
  offline: { word: "Offline", tone: "danger" },
} as const;

export interface AppShellViewProps {
  address: string;
  onOpen: (address: string) => void;
  /** The link to the computer the app is on. */
  link: Link;
  computers: ScreenState<Computer[]>;
  /** The id of the computer the app is on; null before the list is read or when nothing is paired. */
  current: string | null;
  /** More open from the start, and a place in the hand: a test draws them so. */
  more?: boolean | undefined;
  dragged?: PlaceId | undefined;
  children: ReactNode;
}

export function AppShellView({ address, onOpen, link, computers, current, more: openMore = false, dragged, children }: AppShellViewProps) {
  const { prefs, change, reset } = useAppPrefs();
  const [arranging, setArranging] = useState(openMore);
  const phone = widthClassOf(useViewportWidth()) === "phone";
  const place = appPlaceOf(address);
  const { bar, more } = splitPlaces(prefs.tabs);
  const nameOf = usePlaceName();
  const named = (places: AppPlaceDef[]) => places.map(({ id, icon }) => ({ id, icon, label: nameOf(id) }));
  const computer = computers.data?.find((row) => row.id === current);
  const loading = computers.status === "loading";
  return (
    <AppShell
      destinations={named(bar)}
      more={named(more)}
      active={place}
      onNavigate={(id) => onOpen(APP_PLACES[id as PlaceId].address)}
      onMore={() => setArranging(true)}
      host={{
        name: computer?.name ?? null,
        ...(computer || loading ? HOST_STATE[loading ? "checking" : link.connection] : { word: "Not paired", tone: "muted" as const }),
        onPress: () => onOpen("/computers"),
      }}
      banner={<ConnectionNotice link={link} computer={computer} />}
      sheet={
        arranging ? (
          <MoreSheet
            order={prefs.tabs}
            current={place}
            phone={phone}
            onOrder={(tabs) => change({ tabs })}
            onReset={() => reset("tabs")}
            onOpen={(id) => {
              setArranging(false);
              onOpen(APP_PLACES[id].address);
            }}
            onClose={() => setArranging(false)}
            dragged={dragged}
          />
        ) : null
      }
    >
      {children}
    </AppShell>
  );
}

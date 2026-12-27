import { useState, type ReactNode } from "react";
import type { PlaceId } from "../../design/contract/appPrefs";
import type { ScreenState } from "../../design/contract/common";
import type { Computer } from "../../design/contract/computers";
import { AppShell, useViewportWidth, widthClassOf } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { ComputersSheet } from "./ComputersSheet";
import { ConnectionNotice, type Link } from "./ConnectionNotice";
import { COMPUTERS_ADDRESS, COMPUTER_STATE, PAIR_ADDRESS } from "./computers";
import { MoreSheet } from "./MoreSheet";
import { APP_PLACES, appPlaceOf, splitPlaces, usePlaceName, type AppPlaceDef } from "./places";

// The app shell (Spec 16 section 15): the places in the person's own order, in a bottom bar with More on a phone and in a
// side rail on a tablet; the computer the app is on under every place's title; the connection banner; and More, where the
// places are put in order. The line under a title opens the computers. The order is this device's preference (`useAppPrefs`).

/** The word and dot of the line under a large title: a computer that does not answer is called as in the lists. */
const HOST_STATE = {
  checking: { word: "Connecting", tone: "warning" },
  connected: { word: "Connected", tone: "success" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: COMPUTER_STATE.unreachable,
  offline: { word: "Offline", tone: "danger" },
} as const;

export type AppSheet = "more" | "computers";

export interface AppShellViewProps {
  address: string;
  onOpen: (address: string) => void;
  /** The link to the computer the app is on. */
  link: Link;
  computers: ScreenState<Computer[]>;
  /** The id of the computer the app is on; null before the list is read or when nothing is paired. */
  current: string | null;
  /** The one that is tried after a tap in the list. */
  opening?: string | null | undefined;
  onComputer: (id: string) => void;
  onComputersRetry: () => void;
  /** A sheet open from the start, and a place in the hand: a test draws them so. */
  sheet?: AppSheet | undefined;
  dragged?: PlaceId | undefined;
  children: ReactNode;
}

export function AppShellView({ address, onOpen, link, computers, current, opening = null, onComputer, onComputersRetry, sheet: openSheet, dragged, children }: AppShellViewProps) {
  const { prefs, change, reset } = useAppPrefs();
  const [sheet, setSheet] = useState<AppSheet | null>(openSheet ?? null);
  // A sheet of the shell stands over the page it was opened on, and ends when another page comes.
  const [over, setOver] = useState(address);
  if (over !== address) {
    setOver(address);
    setSheet(null);
  }
  const phone = widthClassOf(useViewportWidth()) === "phone";
  const place = appPlaceOf(address);
  const { bar, more } = splitPlaces(prefs.tabs);
  const nameOf = usePlaceName();
  const named = (places: AppPlaceDef[]) => places.map(({ id, icon }) => ({ id, icon, label: nameOf(id) }));
  const computer = computers.data?.find((row) => row.id === (opening ?? current));
  const trying = opening !== null || computers.status === "loading";
  const close = () => setSheet(null);
  const go = (to: string) => {
    close();
    onOpen(to);
  };
  return (
    <AppShell
      destinations={named(bar)}
      more={named(more)}
      active={place}
      onNavigate={(id) => onOpen(APP_PLACES[id as PlaceId].address)}
      onMore={() => setSheet("more")}
      host={{
        name: computer?.name ?? null,
        ...(link.ended && !trying
          ? COMPUTER_STATE.revoked
          : computer || trying
            ? HOST_STATE[trying ? "checking" : link.connection]
            : { word: "Not paired", tone: "muted" as const }),
        onPress: () => setSheet("computers"),
      }}
      banner={opening === null ? <ConnectionNotice link={{ ...link, onPair: () => go(PAIR_ADDRESS) }} computer={computer} /> : null}
      sheet={
        sheet === "more" ? (
          <MoreSheet
            order={prefs.tabs}
            current={place}
            phone={phone}
            onOrder={(tabs) => change({ tabs })}
            onReset={() => reset("tabs")}
            onOpen={(id) => go(APP_PLACES[id].address)}
            onClose={close}
            dragged={dragged}
          />
        ) : sheet === "computers" ? (
          <ComputersSheet
            state={computers}
            current={current}
            opening={opening}
            onOpen={(id) => {
              close();
              onComputer(id);
            }}
            onRetry={onComputersRetry}
            onPair={() => go(PAIR_ADDRESS)}
            onAll={() => go(COMPUTERS_ADDRESS)}
            onClose={close}
          />
        ) : null
      }
    >
      {children}
    </AppShell>
  );
}

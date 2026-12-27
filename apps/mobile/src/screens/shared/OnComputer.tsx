import { Fragment, type ReactNode } from "react";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import type { PlaceId } from "../../design/contract/appPrefs";
import { Screen } from "../../design/primitives";
import { usePlaceName } from "../app-shell/places";

// What is on a page belongs to the computer it was opened on. A page that changes something gets the way to that computer
// once and keeps it, so its calls go there whatever the app shows next; another computer gets a page of its own.

const names = new WeakMap<Transport, number>();
let known = 0;

function nameOf(transport: Transport): string {
  const name = names.get(transport) ?? (known += 1);
  names.set(transport, name);
  return String(name);
}

/** A place of a computer this device has no key for (any more): its title alone. The banner over it says why, once, with the
 * way to pair again: nothing here can be read, so nothing asks to try again. */
export function NoKey({ place }: { place: PlaceId }) {
  return (
    <Screen title={usePlaceName()(place)} large host>
      {null}
    </Screen>
  );
}

export function OnComputer({ place, children }: { place: PlaceId; children: (transport: Transport) => ReactNode }) {
  const { transport } = useConnection();
  return transport === null ? <NoKey place={place} /> : <Fragment key={nameOf(transport)}>{children(transport)}</Fragment>;
}

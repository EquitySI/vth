import { Fragment, type ReactNode } from "react";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";

// What is on a page belongs to the computer it was opened on. A page that changes something gets the way to that computer
// once and keeps it, so its calls go there whatever the app shows next; another computer gets a page of its own.

const names = new WeakMap<Transport, number>();
let known = 0;

function nameOf(transport: Transport | null): string {
  if (transport === null) {
    return "none";
  }
  const name = names.get(transport) ?? (known += 1);
  names.set(transport, name);
  return String(name);
}

export function OnComputer({ children }: { children: (transport: Transport | null) => ReactNode }) {
  const { transport } = useConnection();
  return <Fragment key={nameOf(transport)}>{children(transport)}</Fragment>;
}

import { useEffect, useEffectEvent, useRef } from "react";

// A screen's view (filters, sort, page, tab) and its address kept in step, so reload and Back bring the view
// back and a link to it can be sent. The screen stays pure: the route gives the address in and takes it out.

/** How long a view rests before it is written to the address: a search is one entry, not one per letter. */
export const ADDRESS_PAUSE_MS = 400;

export function useAddressSync(
  /** The address of the view on the screen. */
  current: string,
  /** The address the screen was given; left out where there is no address bar (the gallery, a test). */
  incoming: string | undefined,
  /** Write the address of a view the person changed. */
  push: (address: string) => void,
  /** Read the view of an address that changed under the screen: Back, Forward, a link. */
  restore: (address: string) => void,
) {
  const known = useRef(incoming ?? current);
  const read = useEffectEvent(restore);
  const write = useEffectEvent(push);
  useEffect(() => {
    if (incoming !== undefined && incoming !== known.current) {
      known.current = incoming;
      read(incoming);
    }
  }, [incoming]);
  useEffect(() => {
    if (current === known.current) {
      return undefined;
    }
    const timer = setTimeout(() => {
      known.current = current;
      write(current);
    }, ADDRESS_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [current]);
}

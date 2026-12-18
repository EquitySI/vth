import { useEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";

// Reading a value off a chart: a mouse over it, a finger pressed and held on it or the arrow keys pick one point,
// and the chart writes it out.

/** Where a key moves the picked point. `null` puts the readout away; `undefined` is a key that is not ours, so
 * Escape with nothing picked still closes the dialog around the chart. */
export function stepPoint(key: string, index: number | null, count: number, pageSize?: number): number | null | undefined {
  if (count <= 0) {
    return undefined;
  }
  const last = count - 1;
  const page = pageSize ?? Math.max(1, Math.round(count / 10));
  const clamp = (value: number) => Math.min(last, Math.max(0, value));
  switch (key) {
    case "ArrowLeft":
    case "ArrowDown":
      return index === null ? last : clamp(index - 1);
    case "ArrowRight":
    case "ArrowUp":
      return index === null ? 0 : clamp(index + 1);
    case "PageDown":
      return index === null ? last : clamp(index - page);
    case "PageUp":
      return index === null ? 0 : clamp(index + page);
    case "Home":
      return 0;
    case "End":
      return last;
    case "Escape":
      return index === null ? undefined : null;
    default:
      return undefined;
  }
}

export interface GridCell {
  row: number;
  column: number;
}

/** Where a key moves the picked cell of a square grid of `size`; `null` and `undefined` as in `stepPoint`. */
export function stepCell(key: string, cell: GridCell | null, size: number): GridCell | null | undefined {
  if (size <= 0) {
    return undefined;
  }
  if (key === "Escape") {
    return cell === null ? undefined : null;
  }
  const move: Record<string, GridCell> = {
    ArrowUp: { row: -1, column: 0 },
    ArrowDown: { row: 1, column: 0 },
    ArrowLeft: { row: 0, column: -1 },
    ArrowRight: { row: 0, column: 1 },
    Home: { row: 0, column: -size },
    End: { row: 0, column: size },
  };
  const by = move[key];
  if (!by) {
    return undefined;
  }
  // The first press lands on the first pair, not on a series against itself.
  if (cell === null) {
    return { row: 0, column: Math.min(1, size - 1) };
  }
  const clamp = (value: number) => Math.min(size - 1, Math.max(0, value));
  return { row: clamp(cell.row + by.row), column: clamp(cell.column + by.column) };
}

/** The index of the value in a rising list that is nearest to `target`; the list is not empty. */
export function nearestIndex(rising: readonly number[], target: number): number {
  let low = 0;
  let high = rising.length - 1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((rising[middle] ?? 0) < target) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  const before = rising[low - 1];
  return before !== undefined && target - before <= (rising[low] ?? 0) - target ? low - 1 : low;
}

/** The index of the last point on or before `t`; the points rise in time, and `t` is not before the first. */
export function onOrBefore(points: readonly { t: number }[], t: number): number {
  let low = 0;
  let high = points.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if ((points[middle]?.t ?? 0) <= t) {
      low = middle;
    } else {
      high = middle - 1;
    }
  }
  return low;
}

/** The index a share of the way along (0 the first, 1 the last), for evenly spaced points. */
export function indexAtShare(share: number, count: number): number {
  return Math.round(Math.min(1, Math.max(0, share)) * Math.max(0, count - 1));
}

/** Calls `away` on a press outside the element, while `active`: a readout left by a tap goes with the next one. */
export function useTapAway(active: boolean, away: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  const latest = useRef(away);
  useEffect(() => {
    latest.current = away;
  });
  useEffect(() => {
    if (!active) {
      return undefined;
    }
    const onDown = (event: Event) => {
      if (event.target instanceof Node && !ref.current?.contains(event.target)) {
        latest.current();
      }
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [active]);
  return ref;
}

/** A finger must rest this long before the chart reads its point, so a swipe over a chart still scrolls. */
export const HOLD_MS = 350;
/** How long the label stays after the finger lifts (Spec 16 section 17.4). */
export const LINGER_MS = 2000;
/** A finger that moves further than this before the hold is scrolling, not pointing. */
const SLOP_PX = 8;

interface Touch {
  x: number;
  y: number;
  element: HTMLElement;
  holding: boolean;
  timer: ReturnType<typeof setTimeout>;
}

export interface Scrub {
  /** The element a press outside of clears the readout. */
  area: ReturnType<typeof useTapAway>;
  /** The picked point, or null. */
  index: number | null;
  /** The element that lies over the plot takes this ref: it keeps the page still under a held finger. */
  control: (element: HTMLElement | null) => void;
  /** Handlers for the element that lies over the plot. */
  handlers: {
    onPointerDown: (event: PointerEvent<HTMLElement>) => void;
    onPointerMove: (event: PointerEvent<HTMLElement>) => void;
    onPointerUp: (event: PointerEvent<HTMLElement>) => void;
    onPointerCancel: (event: PointerEvent<HTMLElement>) => void;
    onPointerLeave: (event: PointerEvent<HTMLElement>) => void;
    onContextMenu: (event: MouseEvent<HTMLElement>) => void;
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
    onBlur: () => void;
  };
}

/** The picked point of a chart of `count` points: a mouse hovers, a finger presses and holds, the arrow keys
 * step. `indexAt` turns a share of the width into a point. */
export interface ScrubOptions {
  /** How many points PageUp and PageDown move; a tenth of the points when not given. */
  page?: number | undefined;
  /** A tap places the readout and it stays until a press elsewhere, instead of a press and hold that lingers. */
  tap?: boolean | undefined;
}

export function useScrub(count: number, indexAt: (share: number) => number, defaultShare?: number, options: ScrubOptions = {}): Scrub {
  const [picked, setPicked] = useState<number | null>(() => (defaultShare === undefined || count === 0 ? null : indexAt(defaultShare)));
  const index = picked === null || count === 0 ? null : Math.min(picked, count - 1);
  const touch = useRef<Touch | null>(null);
  const linger = useRef<ReturnType<typeof setTimeout> | null>(null);
  // While the label lingers after a touch, nothing else takes it away: it goes when its time is up.
  const dismiss = () => {
    if (linger.current === null && !touch.current?.holding) {
      setPicked(null);
    }
  };
  const area = useTapAway(index !== null, dismiss);

  const stopTimers = () => {
    if (touch.current) {
      clearTimeout(touch.current.timer);
      touch.current = null;
    }
    if (linger.current !== null) {
      clearTimeout(linger.current);
      linger.current = null;
    }
  };
  const stop = useRef(stopTimers);
  useEffect(() => {
    stop.current = stopTimers;
  });
  useEffect(() => () => stop.current(), []);

  // A browser scrolls the page under a moving finger unless the move is refused, and a handler React adds cannot
  // refuse it. Only a held finger is refused: a swipe that starts on a chart scrolls as it does anywhere.
  const [element, setElement] = useState<HTMLElement | null>(null);
  useEffect(() => {
    if (!element) {
      return undefined;
    }
    const still = (event: Event) => {
      if (touch.current?.holding) {
        event.preventDefault();
      }
    };
    element.addEventListener("touchmove", still, { passive: false });
    return () => element.removeEventListener("touchmove", still);
  }, [element]);

  const pickAt = (target: HTMLElement, clientX: number) => {
    const box = target.getBoundingClientRect();
    if (box.width > 0 && count > 0) {
      setPicked(indexAt(Math.min(1, Math.max(0, (clientX - box.left) / box.width))));
    }
  };
  const lift = () => {
    const held = touch.current;
    if (!held) {
      return;
    }
    clearTimeout(held.timer);
    touch.current = null;
    if (held.holding) {
      linger.current = setTimeout(() => {
        linger.current = null;
        setPicked(null);
      }, LINGER_MS);
    }
  };

  return {
    area,
    index,
    control: setElement,
    handlers: {
      onPointerDown: (event) => {
        if (event.pointerType !== "touch") {
          stopTimers();
          pickAt(event.currentTarget, event.clientX);
          return;
        }
        const showing = linger.current !== null;
        stopTimers();
        if (showing) {
          setPicked(null);
        }
        const target = event.currentTarget;
        const held: Touch = {
          x: event.clientX,
          y: event.clientY,
          element: target,
          holding: false,
          timer: setTimeout(() => {
            held.holding = true;
            pickAt(held.element, held.x);
          }, HOLD_MS),
        };
        touch.current = held;
      },
      onPointerMove: (event) => {
        if (event.pointerType !== "touch") {
          pickAt(event.currentTarget, event.clientX);
          return;
        }
        const held = touch.current;
        if (!held) {
          return;
        }
        if (held.holding) {
          pickAt(held.element, event.clientX);
        } else if (Math.hypot(event.clientX - held.x, event.clientY - held.y) > SLOP_PX) {
          clearTimeout(held.timer);
          touch.current = null;
        }
      },
      onPointerUp: (event) => {
        if (event.pointerType === "touch") {
          const held = touch.current;
          // A finger that lifts without moving or holding is a tap.
          if (options.tap === true && held && !held.holding) {
            pickAt(held.element, event.clientX);
          }
          lift();
        }
      },
      onPointerCancel: (event) => {
        if (event.pointerType === "touch") {
          lift();
        }
      },
      // A finger that lifts "leaves" too; its label stays for its time.
      onPointerLeave: (event) => {
        if (event.pointerType === "mouse") {
          setPicked(null);
        }
      },
      // A long press must not open the browser's menu over the label.
      onContextMenu: (event) => {
        if (touch.current) {
          event.preventDefault();
        }
      },
      onKeyDown: (event) => {
        const next = stepPoint(event.key, index, count, options.page);
        if (next !== undefined) {
          event.preventDefault();
          event.stopPropagation();
          stopTimers();
          setPicked(next);
        }
      },
      onBlur: dismiss,
    },
  };
}

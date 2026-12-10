import { useEffect, useRef, useState } from "react";
import type { GestureResponderEvent, LayoutChangeEvent } from "react-native";

// Reading a value off a chart: a finger pressed and held on it picks one point, and the chart writes it out. A swipe
// over a chart still scrolls the page: only a finger that rests first points. Where the web has the arrow keys, a
// screen reader's increment and decrement actions step the picked point.

/** Where a key moves the picked point. `null` puts the readout away; `undefined` is a key that is not ours, so
 * Escape with nothing picked still closes the dialog around the chart. */
export function stepPoint(key: string, index: number | null, count: number): number | null | undefined {
  if (count <= 0) {
    return undefined;
  }
  const last = count - 1;
  const page = Math.max(1, Math.round(count / 10));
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

/** A finger must rest this long before the chart reads its point, so a swipe over a chart still scrolls. */
export const HOLD_MS = 350;
/** How long the label stays after the finger lifts (Spec 16 section 17.4). */
export const LINGER_MS = 2000;
/** A finger that moves further than this before the hold is scrolling, not pointing. */
const SLOP = 8;

interface Touch {
  x: number;
  y: number;
  holding: boolean;
  timer: ReturnType<typeof setTimeout>;
}

export interface Scrub {
  /** The picked point, or null. */
  index: number | null;
  /** The element that lies over the plot is as wide as this. */
  width: number;
  /** Handlers for the element that lies over the plot. */
  handlers: {
    onLayout: (event: LayoutChangeEvent) => void;
    onStartShouldSetResponder: () => boolean;
    onMoveShouldSetResponder: () => boolean;
    onResponderTerminationRequest: () => boolean;
    onResponderGrant: (event: GestureResponderEvent) => void;
    onResponderMove: (event: GestureResponderEvent) => void;
    onResponderRelease: () => void;
    onResponderTerminate: () => void;
  };
  /** Step the picked point by a key's name, as a screen reader's increment and decrement do. */
  step: (key: string) => void;
}

/** The picked point of a chart of `count` points: a finger presses and holds. `indexAt` turns a share of the width
 * into a point. */
export function useScrub(count: number, indexAt: (share: number) => number, defaultShare?: number): Scrub {
  const [picked, setPicked] = useState<number | null>(() => (defaultShare === undefined || count === 0 ? null : indexAt(defaultShare)));
  const [width, setWidth] = useState(0);
  const index = picked === null || count === 0 ? null : Math.min(picked, count - 1);
  const touch = useRef<Touch | null>(null);
  const linger = useRef<ReturnType<typeof setTimeout> | null>(null);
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

  const pickAt = (x: number) => {
    if (width > 0 && count > 0) {
      setPicked(indexAt(Math.min(1, Math.max(0, x / width))));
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
    index,
    width,
    step: (key) => {
      const next = stepPoint(key, index, count);
      if (next !== undefined) {
        stopTimers();
        setPicked(next);
      }
    },
    handlers: {
      onLayout: (event) => setWidth(event.nativeEvent.layout.width),
      onStartShouldSetResponder: () => true,
      // Once the finger moves before it has rested, the page scrolls: the chart lets go.
      onMoveShouldSetResponder: () => false,
      onResponderTerminationRequest: () => !touch.current?.holding,
      onResponderGrant: (event) => {
        const showing = linger.current !== null;
        stopTimers();
        if (showing) {
          setPicked(null);
        }
        const { locationX, pageX, pageY } = event.nativeEvent;
        const held: Touch = {
          x: pageX,
          y: pageY,
          holding: false,
          timer: setTimeout(() => {
            held.holding = true;
            pickAt(locationX);
          }, HOLD_MS),
        };
        touch.current = held;
      },
      onResponderMove: (event) => {
        const held = touch.current;
        if (!held) {
          return;
        }
        const { locationX, pageX, pageY } = event.nativeEvent;
        if (held.holding) {
          pickAt(locationX);
        } else if (Math.hypot(pageX - held.x, pageY - held.y) > SLOP) {
          clearTimeout(held.timer);
          touch.current = null;
        }
      },
      onResponderRelease: lift,
      onResponderTerminate: lift,
    },
  };
}

import {
  useEffect,
  useRef,
  type PointerEvent as ReactPointerEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";

// Every popup, menu, dialog, sheet, popover and palette is a layer. The rule for all of them: a click outside closes it,
// Escape closes it, and the focus goes back to what opened it. Escape goes to the top layer only (a select inside a
// dialog closes before the dialog does), and a layer that cannot close yet (an action is on its way) says why instead of
// ignoring the key. The pieces here are shared; a primitive does not write its own Escape listener.

interface Entry {
  open: () => LayerOptions;
}

export interface LayerOptions {
  /** Escape was pressed on this layer and it is the top one. */
  onEscape: () => void;
  /** False while the layer cannot close (an action is on its way): `onBlocked` runs instead of `onEscape`. */
  canClose?: boolean | undefined;
  onBlocked?: (() => void) | undefined;
}

const stack: Entry[] = [];

function onKey(event: KeyboardEvent): void {
  if (event.key !== "Escape" || event.isComposing) {
    return;
  }
  const top = stack[stack.length - 1];
  if (!top) {
    return;
  }
  const layer = top.open();
  event.preventDefault();
  // The layer takes the key: a table or a field behind it does not also act on it.
  event.stopImmediatePropagation();
  if (layer.canClose === false) {
    layer.onBlocked?.();
  } else {
    layer.onEscape();
  }
}

let listening = false;

/** Registers a layer while `open`. The latest options are read when the key arrives, so a new closure is free. */
export function useLayer(open: boolean, options: LayerOptions): void {
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const entry: Entry = { open: () => latest.current };
    stack.push(entry);
    if (!listening) {
      listening = true;
      document.addEventListener("keydown", onKey, true);
    }
    return () => {
      stack.splice(stack.indexOf(entry), 1);
      if (stack.length === 0) {
        listening = false;
        document.removeEventListener("keydown", onKey, true);
      }
    };
  }, [open]);
}

/** After a press outside closed a popup: the focus goes to the control that opened it, unless the press landed on another
 * control (which has taken it by now). */
export function returnFocus(to: HTMLElement | null | undefined): void {
  setTimeout(() => {
    const on = document.activeElement;
    if (to?.isConnected && (!on || on === document.body)) {
      to.focus();
    }
  }, 0);
}

/** Props for the dimmed layer behind a modal: a press that starts and ends on it (not a drag from the box into it)
 * is a press outside. `allow` says whether it may close now; when it may not, `refuse` runs (and says why). */
export function useScrim(
  onOutside: () => void,
  allow: () => boolean,
  refuse?: () => void,
) {
  // null: no press was seen (a click made by script or by assistive tech), which counts as a press on the target.
  const down = useRef<boolean | null>(null);
  const latest = useRef({ onOutside, allow, refuse });
  useEffect(() => {
    latest.current = { onOutside, allow, refuse };
  });
  const press = () => {
    const now = latest.current;
    if (now.allow()) {
      now.onOutside();
    } else {
      now.refuse?.();
    }
  };
  return {
    onPointerDown: (event: ReactPointerEvent<HTMLElement>) => {
      down.current = event.target === event.currentTarget;
    },
    onClick: (event: ReactMouseEvent<HTMLElement>) => {
      const started = down.current !== false;
      down.current = null;
      if (started && event.target === event.currentTarget) {
        press();
      }
    },
  };
}

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import sidebarCss from "../../design/primitives/sidebar.module.css";
import { DOCK_DEFAULT, DOCK_MIN, clampDock, dockLimit, dockWidthText, widthForDrag, widthForKey } from "../../screens/dock/size";

// The dock's left edge: the sidebar's separator (the same strip, keys and pointer capture) on the other side of the page.
// A drag writes the width to the panel's style and nothing renders; the stored width hears of it once, on release. A
// double press puts the default back.

export interface DockEdgeProps {
  width: number;
  /** The body beside the sidebar, in px: the page keeps its least width in it. */
  room: number;
  onWidth: (width: number) => void;
}

/** The edge sits at the start of the panel, where the sidebar's sits at its end. */
const AT_START = { insetInlineStart: 0, insetInlineEnd: "auto", zIndex: 10 } as const;

export function DockEdge({ width, room, onWidth }: DockEdgeProps) {
  const drag = useRef<{ x: number; width: number; now: number } | null>(null);
  const write = (edge: HTMLElement, value: number) => {
    const panel = edge.parentElement;
    if (panel) {
      panel.style.setProperty("--dock-w", `${value}px`);
    }
  };
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const to = widthForKey(event.key, event.shiftKey, width, room);
    if (to !== null) {
      event.preventDefault();
      onWidth(to);
    }
  };
  return (
    <div
      className={sidebarCss.edge}
      style={AT_START}
      role="separator"
      aria-label="Chat panel width"
      aria-orientation="vertical"
      aria-valuenow={width}
      aria-valuemin={DOCK_MIN}
      aria-valuemax={dockLimit(room)}
      aria-valuetext={dockWidthText(width, room)}
      tabIndex={0}
      title="Drag to resize. Double press to reset."
      onKeyDown={onKey}
      onDoubleClick={() => onWidth(clampDock(DOCK_DEFAULT, room))}
      onPointerDown={(event: PointerEvent<HTMLDivElement>) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture?.(event.pointerId);
        drag.current = { x: event.clientX, width, now: width };
      }}
      onPointerMove={(event: PointerEvent<HTMLDivElement>) => {
        const started = drag.current;
        if (started) {
          started.now = widthForDrag(started.width, started.x, event.clientX, room);
          write(event.currentTarget, started.now);
        }
      }}
      onPointerUp={(event: PointerEvent<HTMLDivElement>) => {
        const done = drag.current;
        drag.current = null;
        if (done) {
          write(event.currentTarget, done.now);
          onWidth(done.now);
        }
      }}
      onPointerCancel={(event: PointerEvent<HTMLDivElement>) => {
        drag.current = null;
        write(event.currentTarget, width);
      }}
    />
  );
}

/** The window's width and the body beside the sidebar (the window less the sidebar that sits beside the page, not over it),
 * measured again when the window or the sidebar changes size. */
export function useDockRoom(): { windowWidth: number; room: number } {
  const measure = () => {
    if (typeof window === "undefined") {
      return { windowWidth: 0, room: 0 };
    }
    const bar = document.querySelector<HTMLElement>('aside[aria-label="Sidebar"]:not([data-over])');
    const side = bar ? bar.getBoundingClientRect().width : 0;
    return { windowWidth: window.innerWidth, room: Math.max(0, window.innerWidth - side) };
  };
  const [size, setSize] = useState(measure);
  useEffect(() => {
    const again = () => {
      const next = measure();
      setSize((was) => (was.windowWidth === next.windowWidth && was.room === next.room ? was : next));
    };
    again();
    window.addEventListener("resize", again);
    const bar = document.querySelector('aside[aria-label="Sidebar"]');
    const watch = typeof ResizeObserver === "undefined" || !bar ? null : new ResizeObserver(again);
    if (bar) {
      watch?.observe(bar);
    }
    return () => {
      window.removeEventListener("resize", again);
      watch?.disconnect();
    };
  }, []);
  return size;
}

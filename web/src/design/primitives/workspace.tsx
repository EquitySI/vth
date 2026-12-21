import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { DeviceProvider, useDevice } from "./device";
import { breakpoint, layout } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { returnFocus, useLayer } from "./layers";
import { PaneProvider } from "./layout";
import { NavLink, type NavTarget } from "./navlink";
import { SectionNavProvider, SectionTabs, useSectionNav, type SectionNav } from "./sectiontabs";
import type { Tone } from "./text";
import css from "./workspace.module.css";
import { MainLinkProvider } from "./mainlink";
import { Spinner } from "./spinner";

// The PC workspace (round 4 of Spec 16 section 14): the sidebar, a top bar of one line, one view under
// it and the Agent Dock beside the view. Nothing opens a tab or a window: a link changes the address.

export interface WorkspaceProps {
  /** Drawn while the sidebar shows. */
  sidebar?: ReactNode;
  topBar: ReactNode;
  /** Under the top bar: what is wrong with the connection. */
  banner?: ReactNode;
  /** A remote that does not reach its main (UX-10 W4): why nothing can be done. The view is the last copy, drawn grey,
   * and its action buttons are off with this reason. */
  blocked?: string | null | undefined;
  /** This window is a remote of the main: the controls the main refuses from one are not drawn. */
  remote?: boolean | undefined;
  /** Names the view: a new one starts at its top. */
  viewKey: string;
  children: ReactNode;
  /** The toast stack, drawn over the end of the view. */
  toasts?: ReactNode;
  /** Drawn while the Agent Dock is open: beside the view, or over it in a narrow window. */
  dock?: ReactNode;
  /** The tabs of the section the open address belongs to: the pages draw them under their title. */
  sectionNav?: SectionNav | null | undefined;
  /** Closes the dock: Escape and a press outside do it while the dock is a sheet over the view. */
  onCloseDock?: (() => void) | undefined;
  /** The width the viewer chose for the dock beside the view; the default when left out. The page keeps its minimum
   * width, so the dock may be drawn narrower than this when the window is. */
  dockWidth?: number | undefined;
  /** The dock's left edge was moved: a drag, an arrow key, Home, End or a double press (the default again). */
  onDockWidth?: ((width: number) => void) | undefined;
  /** The dock fills the page area beside the sidebar. Escape ends it. */
  dockMaximized?: boolean | undefined;
  onDockRestore?: (() => void) | undefined;
}

/** The widest the dock may be in a body that is `room` px wide: the page beside it keeps `dockPageMin`, unless that
 * would take the dock under its own least width. */
export function dockLimit(room: number): number {
  return room > 0 ? Math.max(layout.dockMin, Math.min(layout.dockMax, room - layout.dockPageMin)) : layout.dockMax;
}

export const clampDock = (width: number, room: number): number => Math.min(dockLimit(room), Math.max(layout.dockMin, Math.round(width)));

/** What the edge says of its width, for a screen reader: why it stops where it does. */
export function dockWidthText(width: number, room: number): string {
  const widest = dockLimit(room);
  if (width >= widest) {
    return widest < layout.dockMax ? `${width} pixels, the widest that leaves the page ${layout.dockPageMin} pixels` : `${width} pixels, the widest`;
  }
  return width <= layout.dockMin ? `${width} pixels, the narrowest` : `${width} pixels`;
}

interface DockEdgeProps {
  width: number;
  room: number;
  onWidth: (width: number) => void;
}

/** The dock's left edge: the same strip and behaviour as the sidebar's, on the other side. Dragging writes the width to
 * the panel's style and nothing renders; the state hears of it once, on release. Left widens, Right narrows (the edge
 * moves with the arrow); Shift moves four steps; Home and End are the least and the most. */
function DockEdge({ width, room, onWidth }: DockEdgeProps) {
  const drag = useRef<{ x: number; width: number; now: number } | null>(null);
  const widest = dockLimit(room);
  const onKey = (event: KeyboardEvent) => {
    const step = event.shiftKey ? layout.dockStepBig : layout.dockStep;
    const to =
      event.key === "ArrowLeft" ? width + step : event.key === "ArrowRight" ? width - step : event.key === "Home" ? layout.dockMin : event.key === "End" ? widest : null;
    if (to !== null) {
      event.preventDefault();
      onWidth(clampDock(to, room));
    }
  };
  // The edge is the first child of the panel: the panel is what a drag resizes.
  const write = (edge: HTMLElement, value: number) => {
    const panel = edge.parentElement;
    if (panel) {
      panel.style.width = `${value}px`;
    }
  };
  const separator = {
    role: "separator",
    "aria-label": "Chat panel width",
    "aria-orientation": "vertical" as const,
    "aria-valuenow": width,
    "aria-valuemin": layout.dockMin,
    "aria-valuemax": widest,
    "aria-valuetext": dockWidthText(width, room),
    tabIndex: 0,
    title: "Drag to resize. Double press to reset.",
    onKeyDown: onKey,
    onDoubleClick: () => onWidth(clampDock(layout.dockDefault, room)),
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      event.preventDefault();
      event.currentTarget.setPointerCapture?.(event.pointerId);
      drag.current = { x: event.clientX, width, now: width };
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      const started = drag.current;
      if (started) {
        started.now = clampDock(started.width - (event.clientX - started.x), room);
        write(event.currentTarget, started.now);
      }
    },
    onPointerUp: (event: PointerEvent<HTMLDivElement>) => {
      const done = drag.current;
      drag.current = null;
      if (done) {
        write(event.currentTarget, done.now);
        onWidth(done.now);
      }
    },
    onPointerCancel: (event: PointerEvent<HTMLDivElement>) => {
      drag.current = null;
      write(event.currentTarget, width);
    },
  };
  return <div className={css.edge} {...separator} />;
}

export interface DockSizeProps {
  maximized: boolean;
  onToggle: () => void;
}

/** The dock header's button: Maximize fills the page area beside the sidebar, Restore gives the page back. The word
 * shows beside the icon while the pointer or the focus is on it. */
export function DockSize({ maximized, onToggle }: DockSizeProps) {
  const word = maximized ? "Restore" : "Maximize";
  return (
    <button type="button" className={css.sizeButton} aria-label={word} onClick={onToggle}>
      <Icon name={maximized ? "minimize" : "maximize"} size={14} />
      <span className={css.sizeWord}>{word}</span>
    </button>
  );
}

export function Workspace({
  sidebar,
  topBar,
  banner,
  blocked = null,
  remote = false,
  viewKey,
  children,
  toasts,
  dock,
  sectionNav = null,
  onCloseDock,
  dockWidth = layout.dockDefault,
  onDockWidth,
  dockMaximized = false,
  onDockRestore,
}: WorkspaceProps) {
  const frame = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [sheet, setSheet] = useState(false);
  // How wide the area beside the sidebar is: the page keeps its least width, so this bounds the dock.
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const box = body.current;
    if (!box) {
      return undefined;
    }
    const measure = () => setRoom(box.clientWidth);
    measure();
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    watch?.observe(box);
    window.addEventListener("resize", measure);
    return () => {
      window.removeEventListener("resize", measure);
      watch?.disconnect();
    };
  }, []);
  useEffect(() => {
    const box = frame.current;
    if (!box) {
      return undefined;
    }
    const measure = () => setSheet(box.clientWidth > 0 && box.clientWidth < breakpoint.window);
    measure();
    window.addEventListener("resize", measure);
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    watch?.observe(box);
    return () => {
      window.removeEventListener("resize", measure);
      watch?.disconnect();
    };
  }, []);
  const view = useRef<HTMLDivElement>(null);
  const dockBox = useRef<HTMLElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const first = useRef(true);
  const open = Boolean(dock);
  // The dock takes the focus when it opens (the message field, else the dock itself) and gives it back to what
  // opened it when it closes. A dock drawn open from the start keeps the focus where it was.
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (open) {
      const active = document.activeElement;
      opener.current = active instanceof HTMLElement && active !== document.body ? active : document.querySelector<HTMLElement>('header [aria-label^="Agent Dock"]');
      const box = dockBox.current;
      const find = () => box?.querySelector<HTMLElement>("textarea:not(:disabled), input:not(:disabled), [contenteditable]");
      const field = find();
      (field ?? box)?.focus({ preventScroll: true });
      // The dock is still loading: the field comes (or is enabled) later, and takes the focus if the dock still holds it.
      if (!field && box && typeof MutationObserver !== "undefined") {
        const watch = new MutationObserver(() => {
          const late = find();
          if (late) {
            watch.disconnect();
            if (document.activeElement === box) {
              late.focus({ preventScroll: true });
            }
          }
        });
        watch.observe(box, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
        return () => watch.disconnect();
      }
    } else {
      const back = opener.current;
      opener.current = null;
      if (back?.isConnected && (document.activeElement === document.body || document.activeElement === null)) {
        back.focus({ preventScroll: true });
      }
    }
  }, [open]);
  // A dock that is a sheet over the view is a layer (layers.ts): Escape and a press outside it close it, and the focus
  // goes back to the toggle (the effect above). Beside the view it is a pane and stays.
  const asSheet = open && sheet;
  useLayer(asSheet, { onEscape: () => onCloseDock?.() });
  // A maximized dock is a layer too: Escape gives the page back (a menu or a select inside it closes first).
  const filling = open && !sheet && dockMaximized;
  useLayer(filling, { onEscape: () => onDockRestore?.() });
  const shownWidth = clampDock(dockWidth, room);
  useEffect(() => {
    if (!asSheet) {
      return undefined;
    }
    const outside = (event: Event) => {
      const target = event.target;
      if (!(target instanceof Element) || dockBox.current?.contains(target) || target.closest('[role="menu"], [role="listbox"], [role="dialog"]')) {
        return;
      }
      // The toggle closes it itself.
      if (opener.current?.contains(target)) {
        return;
      }
      onCloseDock?.();
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [asSheet, onCloseDock]);
  // A link in the view opens another view, which replaces this one, and the focus would fall to the page. It goes to
  // the same tab of the new view when a tab was pressed, else to the new page itself.
  const inTabs = useRef(false);
  const shown = useRef(viewKey);
  useEffect(() => {
    if (shown.current === viewKey) {
      return;
    }
    shown.current = viewKey;
    const lost = document.activeElement === null || document.activeElement === document.body;
    if (lost && view.current) {
      const next = (inTabs.current ? view.current.querySelector<HTMLElement>('nav a[aria-current="page"]') : null) ?? view.current.querySelector<HTMLElement>("main");
      if (next) {
        if (next.tagName !== "A") {
          next.setAttribute("tabindex", "-1");
        }
        next.focus({ preventScroll: true });
      }
    }
  }, [viewKey]);
  const skip = () => {
    const page = view.current?.querySelector<HTMLElement>("main") ?? view.current;
    if (page) {
      page.setAttribute("tabindex", "-1");
      page.focus();
    }
  };
  return (
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <div ref={frame} className={css.workspace}>
        <a
          className={css.skip}
          href="#view"
          onClick={(event) => {
            event.preventDefault();
            skip();
          }}
        >
          Skip to content
        </a>
        {sidebar}
        <div className={css.column}>
          <MainLinkProvider why={blocked} remote={remote}>
            {topBar}
          </MainLinkProvider>
          {banner ? <div className={css.banner}>{banner}</div> : null}
          <div ref={body} className={css.body}>
            <div
              key={viewKey}
              ref={view}
              id="view"
              className={css.view}
              data-stale={blocked ? true : undefined}
              inert={filling || undefined}
              onFocusCapture={(event) => {
                inTabs.current = event.target instanceof HTMLElement && event.target.closest("nav") !== null;
              }}
            >
              <SectionNavProvider value={sectionNav}>
                <MainLinkProvider why={blocked} remote={remote}>
                  {children}
                </MainLinkProvider>
              </SectionNavProvider>
            </div>
            {toasts}
            {dock ? (
              <aside
                ref={dockBox}
                className={css.dock}
                aria-label="Agent Dock"
                tabIndex={-1}
                data-maximized={filling || undefined}
                style={sheet || filling ? undefined : { width: shownWidth }}
              >
                {sheet || filling ? null : <DockEdge width={shownWidth} room={room} onWidth={(width) => onDockWidth?.(width)} />}
                {dock}
              </aside>
            ) : null}
          </div>
        </div>
      </div>
    </DeviceProvider>
  );
}

export interface ViewLink extends NavTarget {
  id: string;
  label: string;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

export interface TopBarProps {
  /** Shows the sidebar when it is hidden; leave out while it shows. */
  onShowSidebar?: (() => void) | undefined;
  /** At the start of the bar: which machine this is (the main chip). */
  lead?: ReactNode | undefined;
  /** The state and the actions at the end of the bar. */
  children: ReactNode;
}

/** One line: the way back to a hidden sidebar and, at the end, the state of the PC. Where you are is the
 * sidebar's mark and the screen's title. */
export function TopBar({ onShowSidebar, lead, children }: TopBarProps) {
  return (
    <header className={css.bar}>
      {onShowSidebar ? (
        <button type="button" className={css.barButton} aria-label="Show sidebar" title="Show sidebar (Ctrl+B)" onClick={onShowSidebar}>
          <Icon name="panelLeft" size={16} />
        </button>
      ) : null}
      {lead}
      <div className={css.end}>{children}</div>
    </header>
  );
}

export interface BarLinkProps extends NavTarget {
  icon: IconName;
  /** The words beside the icon. */
  text: string;
  /** What a narrow bar shows of them; part of the words, so the name still holds what is seen. */
  short: string;
  tone?: Tone | undefined;
  title?: string | undefined;
}

/** A state of the top bar that opens where it is explained: "Paper running". */
export function BarLink({ icon, text, short, tone, title, href, onPress }: BarLinkProps) {
  return (
    <NavLink className={css.barItem} href={href} onPress={onPress} label={title ?? text} title={title ?? text}>
      <span className={css.tone} data-tone={tone}>
        <Icon name={icon} size={14} />
        <span className={css.barText}>{text}</span>
        <span className={css.barShort}>{short}</span>
      </span>
    </NavLink>
  );
}

/** Something that is wrong, in words; it is read out when it appears. */
export function BarNote({ icon, text, tone, title }: { icon: IconName; text: string; tone: Tone; title?: string | undefined }) {
  return (
    <span className={css.note} data-tone={tone} role="status" title={title}>
      <Icon name={icon} size={14} />
      <span>{text}</span>
    </span>
  );
}

export interface BarToggleProps {
  icon: IconName;
  label: string;
  pressed: boolean;
  /** A spinner on it: something goes on behind. The label says what. */
  busy?: boolean | undefined;
  onPress: () => void;
}

/** An icon button of the top bar that opens and closes a panel. */
export function BarToggle({ icon, label, pressed, busy, onPress }: BarToggleProps) {
  return (
    <button type="button" className={css.barButton} aria-label={label} title={label} aria-pressed={pressed} onClick={onPress}>
      <Icon name={icon} size={16} />
      {busy ? (
        <span className={css.busy} aria-hidden="true">
          <Spinner size="sm" />
        </span>
      ) : null}
    </button>
  );
}

export interface BarCopyProps {
  /** The button's name: "Copy address". */
  label: string;
  /** What goes to the clipboard. */
  value: string;
  /** Drawn already answered. */
  defaultAnswer?: "copied" | "failed" | undefined;
}

/** An icon button of the top bar that copies the view's address and says what happened, in words, under the bar.
 * Without a clipboard (a page served without TLS from another machine) the address is there to select. Give it
 * `key={value}`, so another view starts unanswered. */
export function BarCopy({ label, value, defaultAnswer }: BarCopyProps) {
  const [answer, setAnswer] = useState<"copied" | "failed" | null>(defaultAnswer ?? null);
  const box = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const shown = answer !== null;
  useEffect(() => {
    if (answer !== "copied" || answer === defaultAnswer) {
      return undefined;
    }
    const timer = setTimeout(() => setAnswer(null), 2_500);
    return () => clearTimeout(timer);
  }, [answer, defaultAnswer]);
  // The answer is a layer (layers.ts): Escape and a press outside close it, and the focus goes back to the button.
  useLayer(shown, {
    onEscape: () => {
      setAnswer(null);
      button.current?.focus();
    },
  });
  useEffect(() => {
    if (!shown) {
      return undefined;
    }
    const outside = (event: Event) => {
      if (event.target instanceof Node && !box.current?.contains(event.target)) {
        setAnswer(null);
        returnFocus(button.current);
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [shown]);
  const copy = () => {
    const written = navigator.clipboard?.writeText(value);
    if (written) {
      written.then(
        () => setAnswer("copied"),
        () => setAnswer("failed"),
      );
    } else {
      setAnswer("failed");
    }
  };
  return (
    <span ref={box} className={css.copyBox}>
      <button ref={button} type="button" className={css.barButton} aria-label={label} title={label} onClick={copy}>
        <Icon name={answer === "copied" ? "check" : "link"} size={16} />
      </button>
      <span className={answer ? css.copyAnswer : css.hidden} role="status">
        {answer === "copied" ? "Address copied" : answer === "failed" ? "Could not copy. Select the address:" : ""}
        {answer === "failed" ? (
          <input className={css.copyValue} readOnly aria-label="Address of this view" value={value} onFocus={(event) => event.target.select()} />
        ) : null}
      </span>
    </span>
  );
}

/** The accounts that trade and their Halt button, kept together. */
export function BarGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.group} role="group" aria-label={label}>
      {children}
    </div>
  );
}

export function BarGroupText({ children }: { children: ReactNode }) {
  return <span className={css.groupText}>{children}</span>;
}

/** Two parts of one view: beside each other, or one under the other where the view is narrow. The screen
 * of `main` holds the page's heading. */
export function SideBySide({ first, second, main = "first" }: { first: ReactNode; second?: ReactNode; main?: "first" | "second" }) {
  const nav = useSectionNav();
  const { platform } = useDevice();
  // Two panes on the PC: the section's tabs run above both, at the whole width, so the narrower pane never cuts them.
  const above = Boolean(second) && platform === "pc" && nav !== null && nav.tabs.length > 0 ? nav : null;
  return (
    <div className={css.sidesFrame}>
      {above ? (
        <div className={css.sidesTabs}>
          <SectionTabs label={above.label} tabs={above.tabs} />
        </div>
      ) : null}
      <div className={css.sides} data-split={second ? "" : undefined}>
        <div className={css.side}>
          <PaneProvider focused={!second || main === "first"} tabs={above === null}>
            {first}
          </PaneProvider>
        </div>
        {second ? (
          <div className={css.side}>
            <PaneProvider focused={main === "second"} tabs={false}>
              {second}
            </PaneProvider>
          </div>
        ) : null}
      </div>
    </div>
  );
}

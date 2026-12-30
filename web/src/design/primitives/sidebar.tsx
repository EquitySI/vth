import { useEffect, useId, useRef, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import type { AvatarArt } from "../contract/agents";
import { Avatar, type AvatarStatus } from "./avatar";
import { Icon, type IconName } from "./icons";
import { returnFocus, useLayer } from "./layers";
import { NavLink, type NavTarget } from "./navlink";
import type { Tone } from "./text";
import css from "./sidebar.module.css";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

// The workspace's left sidebar: the product's name, four items (Home, Research, Live and Agents, the one that
// opens into the list of agents), and the system menu at the bottom. Its right edge widens it; it can be hidden.

export interface SidebarProps {
  productName: string;
  width: number;
  min: number;
  max: number;
  /** How far an arrow key moves the edge. */
  step: number;
  onWidth: (width: number) => void;
  onHide: () => void;
  /** It lies over the page (a narrow window): a press beside it closes it. */
  over?: boolean | undefined;
  /** The entries and sections, in a list that scrolls. */
  children: ReactNode;
  /** The installed plugins (`SidebarPlugins`): their own list under the entries, so it stays in reach however long the agent list is. */
  plugins?: ReactNode;
  foot: ReactNode;
}

export function Sidebar(props: SidebarProps) {
  const { width, min, max, step, onWidth, onHide, over } = props;
  // While the edge is dragged the width is written to the aside's style and nothing renders: the new width is given
  // to the state once, on release.
  const drag = useRef<{ x: number; width: number; now: number } | null>(null);
  const aside = useRef<HTMLElement>(null);
  const hide = useRef<HTMLButtonElement>(null);
  // The drawer over the page is a layer: Escape closes it (layers.ts), and the focus goes back to what opened it
  // however it closed (Escape, the scrim, choosing an item), because it is taken away with the drawer.
  useLayer(Boolean(over), { onEscape: onHide });
  useEffect(() => {
    if (!over) {
      return undefined;
    }
    const active = document.activeElement;
    const opener = active instanceof HTMLElement && active !== document.body && !aside.current?.contains(active) ? active : null;
    hide.current?.focus({ preventScroll: true });
    return () => {
      returnFocus(opener ?? document.querySelector<HTMLElement>('header button[aria-label="Show sidebar"]'));
    };
  }, [over]);
  // The arrow keys move the focus across every entry of the bar (Home, Research, Live, Agents, each agent, each plugin), in
  // the order they stand in; Home and End go to the first and the last.
  useEffect(() => {
    const box = aside.current;
    const onKey = (event: globalThis.KeyboardEvent) => {
      const keys = ["ArrowDown", "ArrowUp", "Home", "End"];
      if (!keys.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
        return;
      }
      const entries = Array.from(box?.querySelectorAll<HTMLElement>("a[data-entry]") ?? []);
      const at = entries.findIndex((entry) => entry === document.activeElement);
      if (entries.length === 0 || at === -1) {
        return;
      }
      event.preventDefault();
      const to = event.key === "Home" ? 0 : event.key === "End" ? entries.length - 1 : Math.min(entries.length - 1, Math.max(0, at + (event.key === "ArrowDown" ? 1 : -1)));
      entries[to]?.focus();
    };
    box?.addEventListener("keydown", onKey);
    return () => box?.removeEventListener("keydown", onKey);
  }, []);
  const clamp = (value: number) => Math.min(max, Math.max(min, Math.round(value)));
  const onKey = (event: KeyboardEvent) => {
    const to =
      event.key === "ArrowRight"
        ? width + step
        : event.key === "ArrowLeft"
          ? width - step
          : event.key === "Home"
            ? min
            : event.key === "End"
              ? max
              : null;
    if (to !== null) {
      event.preventDefault();
      onWidth(clamp(to));
    }
  };
  const separator = {
    role: "separator",
    "aria-label": "Sidebar width",
    "aria-orientation": "vertical" as const,
    "aria-valuenow": width,
    "aria-valuemin": min,
    "aria-valuemax": max,
    "aria-valuetext": `${width} pixels`,
    tabIndex: 0,
    onKeyDown: onKey,
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      event.preventDefault();
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { x: event.clientX, width, now: width };
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      const started = drag.current;
      if (started) {
        started.now = clamp(started.width + event.clientX - started.x);
        if (aside.current) {
          aside.current.style.width = `${started.now}px`;
        }
      }
    },
    onPointerUp: () => {
      const done = drag.current;
      drag.current = null;
      if (done) {
        // The state may already hold the width (no move, or a move back); then nothing re-renders, so the property is reset.
        if (aside.current) {
          aside.current.style.width = `${done.now}px`;
        }
        onWidth(done.now);
      }
    },
    onPointerCancel: () => {
      drag.current = null;
      if (aside.current) {
        aside.current.style.width = `${width}px`;
      }
    },
  };
  return (
    <>
      {over ? <button type="button" className={css.scrim} aria-label="Close sidebar" tabIndex={-1} onClick={onHide} /> : null}
      <aside ref={aside} className={css.sidebar} style={{ width }} data-over={over || undefined} aria-label="Sidebar">
        <div className={css.head}>
          <span className={css.mark} aria-hidden="true">
            <Icon name="chart" size={14} />
          </span>
          <span className={css.product}>{props.productName}</span>
          <button ref={hide} type="button" className={css.headButton} aria-label="Hide sidebar" title="Hide sidebar (Ctrl+B)" onClick={onHide}>
            <Icon name="panelLeft" size={16} />
          </button>
        </div>
        <nav className={css.nav} aria-label="Main navigation">
          <div className={css.scroll}>
            <ul className={css.list}>{props.children}</ul>
          </div>
        </nav>
        {props.plugins}
        <div className={css.foot}>{props.foot}</div>
        <div className={css.edge} {...separator} />
      </aside>
    </>
  );
}

export interface SidebarLinkProps extends NavTarget {
  label: string;
  icon: IconName;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

/** One item of the top level: Home, Research or Live. */
export function SidebarLink(props: SidebarLinkProps) {
  return (
    <li>
      <NavLink className={css.entry} href={props.href} onPress={props.onPress} current={props.current} entry>
        <Icon name={props.icon} size={16} />
        <span className={css.leafTitle}>{props.label}</span>
        {props.count ? (
          <>
            {" "}
            <span className={css.count} data-tone={props.count.tone} title={props.count.hint}>
              {props.count.label} <span className={css.hidden}>{props.count.hint}</span>
            </span>
          </>
        ) : null}
      </NavLink>
    </li>
  );
}

export interface SidebarAgentsProps extends NavTarget {
  title: string;
  icon: IconName;
  /** "page": the list itself is open; "true": the address is in the section; false: elsewhere. */
  current: false | "page" | "true";
  open: boolean;
  onToggle: () => void;
  /** A search of the agents; `text` is null while its field is closed. */
  search: { text: string | null; label: string; onSearch: (text: string | null) => void };
  /** The filter button after the search: a `Menu` with the sort and the hide switches. */
  filter: ReactNode;
  add: NavTarget & { label: string };
  /** The rows: `SidebarAgent`, `SidebarMore`, `SidebarNote`, `SidebarBlock`. */
  children: ReactNode;
}

/** The one item of the top level that opens: Agents, with the fold chevron, its search, filter and New agent buttons after its label and
 * the list of agents under it. The arrow keys move between the rows of the list. */
export function SidebarAgents(props: SidebarAgentsProps) {
  const body = useId();
  const field = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const asked = useRef(false);
  const searchButton = useRef<HTMLButtonElement>(null);
  const { search } = props;
  const searching = search.text !== null;
  useEffect(() => {
    if (searching && asked.current) {
      field.current?.focus();
    }
    asked.current = false;
  }, [searching]);
  // One stop in the list: the row that had the focus last, else the open one, else the first. The arrow keys that move
  // between the rows are the sidebar's (`Sidebar`).
  useEffect(() => {
    const box = list.current;
    const stop = (row: HTMLElement | null) => {
      const rows = Array.from(box?.querySelectorAll<HTMLElement>("a[data-agent]") ?? []);
      const keep = row ?? rows.find((item) => item.hasAttribute("aria-current")) ?? rows[0];
      for (const item of rows) {
        item.tabIndex = item === keep ? 0 : -1;
      }
    };
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (target instanceof HTMLElement && target.hasAttribute("data-agent")) {
        stop(target);
      }
    };
    stop(box?.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null);
    box?.addEventListener("focusin", onFocusIn);
    // The rows change (a search, a sort, more rows): the stop is chosen again.
    const watch = typeof MutationObserver === "undefined" || !box ? null : new MutationObserver(() => stop(box.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null));
    if (box) {
      watch?.observe(box, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-current"] });
    }
    return () => {
      box?.removeEventListener("focusin", onFocusIn);
      watch?.disconnect();
    };
  }, []);
  return (
    <li>
      <div role="group" aria-label={props.title}>
        <div className={css.sectionHead}>
          <NavLink className={css.sectionLink} href={props.href} onPress={props.onPress} current={props.current} entry>
            <Icon name={props.icon} size={16} />
            <span className={css.leafTitle}>{props.title}</span>
          </NavLink>
          <button
            type="button"
            className={css.headButton}
            aria-expanded={props.open}
            aria-controls={body}
            aria-label={props.open ? `Collapse ${props.title}` : `Expand ${props.title}`}
            title={props.open ? `Collapse ${props.title}` : `Expand ${props.title}`}
            onClick={props.onToggle}
          >
            <Icon name={props.open ? "chevronDown" : "chevronRight"} size={14} />
          </button>
          <button
            ref={searchButton}
            type="button"
            className={css.headButton}
            aria-label={search.label}
            title={search.label}
            aria-pressed={searching}
            onClick={() => {
              asked.current = !searching;
              search.onSearch(searching ? null : "");
            }}
          >
            <Icon name="search" size={14} />
          </button>
          {props.filter}
          <NavLink className={css.headButton} href={props.add.href} onPress={props.add.onPress} label={props.add.label} title={props.add.label}>
            <Icon name="plus" size={14} />
          </NavLink>
        </div>
        {searching ? (
          <input
            ref={field}
            className={css.search}
            type="search"
            aria-label={search.label}
            placeholder={search.label}
            value={search.text ?? ""}
            onChange={(event) => search.onSearch(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                search.onSearch(null);
                searchButton.current?.focus();
              } else if (event.key === "ArrowDown") {
                event.preventDefault();
                list.current?.querySelector<HTMLElement>("a[data-agent]")?.focus();
              }
            }}
          />
        ) : null}
        <ul id={body} ref={list} className={css.sectionBody} hidden={!props.open}>
          {props.open ? props.children : null}
        </ul>
      </div>
    </li>
  );
}

/** A loading skeleton or a failure, where rows would be. */
export function SidebarBlock({ children }: { children: ReactNode }) {
  return <li className={css.block}>{children}</li>;
}

export interface SidebarAgentProps extends NavTarget {
  name: string;
  /** The muted second line: what it is doing, or what it is for. */
  line: string;
  /** When it last spoke, or "Off". */
  meta: string;
  /** A turn this window streams, or off: the dot on its avatar, and a word for it. */
  status: Extract<AvatarStatus, "replying" | "off"> | null;
  current: boolean;
  /** The mark the owner chose. */
  art?: AvatarArt | undefined;
  /** Its own picture, drawn in place of the mark. */
  src?: string | undefined;
}

/** One agent of the list: its avatar, its name (bold while it is the open one) over a muted line, and at the end
 * when it last spoke. */
export function SidebarAgent(props: SidebarAgentProps) {
  return (
    <li>
      <NavLink className={css.agent} href={props.href} onPress={props.onPress} current={props.current} title={`${props.name}. ${props.line}`} data-agent="" entry>
        <Avatar name={props.name} size={28} art={props.art} src={props.src} status={props.status ?? undefined} />
        <span className={css.agentText}>
          <span className={css.agentName} dir="auto">
            {props.name}
          </span>
          {props.status === "replying" ? <span className={css.hidden}>, replying</span> : null}
          <span className={css.agentLine} dir="auto">
            {props.line}
          </span>
        </span>{" "}
        <span className={css.meta} data-busy={props.status === "replying" || undefined}>
          {props.meta}
        </span>
      </NavLink>
    </li>
  );
}

/** "Show 15 more", under a list that is cut. */
export function SidebarMore({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <li>
      <button type="button" className={css.more} onClick={onPress}>
        {label}
      </button>
    </li>
  );
}

/** A muted line where a list has nothing. */
export function SidebarNote({ children }: { children: ReactNode }) {
  return <li className={css.note}>{children}</li>;
}

export interface SidebarPluginItem extends NavTarget {
  id: string;
  title: string;
  icon: IconName;
  /** This plugin's page is the open one. */
  current: boolean;
}

/** The installed plugins, one entry each under a muted "Plugins" label. The list scrolls inside the bar when there are many (it is a
 * focusable region) and the system menu under it stays where it is. Nothing is drawn for no plugin. */
export function SidebarPlugins({ label, items }: { label: string; items: readonly SidebarPluginItem[] }) {
  const heading = useId();
  if (items.length === 0) {
    return null;
  }
  return (
    <div className={css.plugins}>
      <span id={heading} className={css.pluginsLabel}>
        {label}
      </span>
      <ul className={css.pluginList} {...scrollable} aria-labelledby={heading}>
        {items.map((item) => (
          <li key={item.id}>
            <NavLink className={css.entry} href={item.href} onPress={item.onPress} current={item.current ? "page" : false} title={item.title} entry>
              <Icon name={item.icon} size={16} />
              <span className={css.leafTitle} dir="auto">
                {item.title}
              </span>
            </NavLink>
          </li>
        ))}
      </ul>
    </div>
  );
}

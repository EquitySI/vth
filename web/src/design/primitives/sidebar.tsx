import { useEffect, useId, useRef, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { BotAvatar } from "./chat";
import { Icon, type IconName } from "./icons";
import { NavLink, type NavTarget } from "./navlink";
import type { Tone } from "./text";
import css from "./sidebar.module.css";

// The workspace's left sidebar: the product's name, the sections that open into their views (the bots with
// their chats and schedules among them), and the system menu at the bottom. Its right edge widens it; it can
// be hidden.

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
  /** Entries that stay in sight under that list. */
  pinned?: ReactNode;
  foot: ReactNode;
}

export function Sidebar(props: SidebarProps) {
  const { width, min, max, step, onWidth, onHide, over } = props;
  const drag = useRef<{ x: number; width: number } | null>(null);
  const hide = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (over) {
      hide.current?.focus({ preventScroll: true });
    }
  }, [over]);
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
      drag.current = { x: event.clientX, width };
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      if (drag.current) {
        onWidth(clamp(drag.current.width + event.clientX - drag.current.x));
      }
    },
    onPointerUp: () => {
      drag.current = null;
    },
    onPointerCancel: () => {
      drag.current = null;
    },
  };
  return (
    <>
      {over ? <button type="button" className={css.scrim} aria-label="Close sidebar" tabIndex={-1} onClick={onHide} /> : null}
      <aside className={css.sidebar} style={{ width }} data-over={over || undefined} aria-label="Sidebar">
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
          {props.pinned ? <ul className={css.pinned}>{props.pinned}</ul> : null}
        </nav>
        <div className={css.foot}>{props.foot}</div>
        <div className={css.edge} {...separator} />
      </aside>
    </>
  );
}

export interface SidebarLinkProps extends NavTarget {
  label: string;
  /** Entries of the top level have one; the views of a section have none. */
  icon?: IconName | undefined;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

/** One entry: Home or Schedules, or a view under a section. */
export function SidebarLink(props: SidebarLinkProps) {
  return (
    <li>
      <NavLink className={props.icon ? css.entry : css.view} href={props.href} onPress={props.onPress} current={props.current}>
        {props.icon ? <Icon name={props.icon} size={16} /> : null}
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

export interface SidebarSectionProps {
  title: string;
  icon: IconName;
  open: boolean;
  onToggle: () => void;
  /** A search of the section's rows; `text` is null while its field is closed. */
  search?: { text: string | null; label: string; onSearch: (text: string | null) => void } | undefined;
  add?: (NavTarget & { label: string }) | undefined;
  /** Rows of the list: `SidebarLink`, `SidebarTree`. */
  children: ReactNode;
}

/** An entry of the top level that opens and closes over its views. */
export function SidebarSection(props: SidebarSectionProps) {
  const body = useId();
  const field = useRef<HTMLInputElement>(null);
  const asked = useRef(false);
  const { search } = props;
  const searching = search !== undefined && search.text !== null;
  useEffect(() => {
    if (searching && asked.current) {
      field.current?.focus();
    }
    asked.current = false;
  }, [searching]);
  return (
    <li>
      <div role="group" aria-label={props.title}>
        <div className={css.sectionHead}>
          <button type="button" className={css.sectionToggle} aria-expanded={props.open} aria-controls={body} onClick={props.onToggle}>
            <Icon name={props.icon} size={16} />
            <span className={css.leafTitle}>{props.title}</span>
            <Icon name={props.open ? "chevronDown" : "chevronRight"} size={14} />
          </button>
          {search ? (
            <button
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
          ) : null}
          {props.add ? (
            <NavLink className={css.headButton} href={props.add.href} onPress={props.add.onPress} label={props.add.label} title={props.add.label}>
              <Icon name="plus" size={14} />
            </NavLink>
          ) : null}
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
              }
            }}
          />
        ) : null}
        <ul id={body} className={css.sectionBody} hidden={!props.open}>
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

export function SidebarTree({ children }: { children: ReactNode }) {
  return (
    <li>
      <ul className={css.tree}>{children}</ul>
    </li>
  );
}

export interface SidebarBotProps extends NavTarget {
  name: string;
  /** When it last spoke, "Off", or "Replying" while it is busy; empty when it never spoke. */
  meta: string;
  /** This window streams a turn of it: a dot on its avatar, and `meta` says so in words. */
  busy: boolean;
  current: boolean;
  open: boolean;
  onToggle: () => void;
  /** Its chats and schedules, drawn while it is open. */
  children: ReactNode;
}

export function SidebarBot(props: SidebarBotProps) {
  const body = useId();
  return (
    <li>
      <div className={css.bot} data-current={props.current || undefined}>
        <NavLink className={css.botLink} href={props.href} onPress={props.onPress} current={props.current}>
          <BotAvatar name={props.name} busy={props.busy} />
          <span className={css.botName} dir="auto" title={props.name}>
            {props.name}
          </span>
          {props.meta ? (
            <>
              {" "}
              <span className={css.meta} data-busy={props.busy || undefined}>
                {props.meta}
              </span>
            </>
          ) : null}
        </NavLink>
        <button
          type="button"
          className={css.chevron}
          aria-expanded={props.open}
          aria-controls={body}
          aria-label={`${props.open ? "Collapse" : "Expand"} ${props.name}`}
          onClick={props.onToggle}
        >
          <Icon name={props.open ? "chevronDown" : "chevronRight"} size={14} />
        </button>
      </div>
      <ul id={body} className={css.leaves} hidden={!props.open}>
        {props.open ? props.children : null}
      </ul>
    </li>
  );
}

export interface SidebarLeafProps extends NavTarget {
  icon: IconName;
  /** What the icon says: read before the title. */
  kind: string;
  title: string;
  /** How long ago, when it runs next, or a word such as Paused; empty when there is no time to show. */
  meta: string;
  current: boolean;
}

/** A chat or a schedule under a bot. */
export function SidebarLeaf(props: SidebarLeafProps) {
  return (
    <li>
      <NavLink className={css.leaf} href={props.href} onPress={props.onPress} current={props.current} title={props.title}>
        <Icon name={props.icon} size={14} />
        <span className={css.hidden}>{`${props.kind}: `}</span>
        <span className={css.leafTitle} dir="auto">
          {props.title}
        </span>
        {props.meta ? (
          <>
            {" "}
            <span className={css.meta}>{props.meta}</span>
          </>
        ) : null}
      </NavLink>
    </li>
  );
}

/** "3 more", under a list that is cut. */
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

import type { ReactNode } from "react";
import css from "./appshell.module.css";
import { DeviceProvider, ShellSlotsProvider, useViewportWidth, widthClassOf, type ShellSlots, type WidthClass } from "./device";
import { Icon, type IconName } from "./icons";
import { NavLink } from "./navlink";
import type { ViewLink } from "./workspace";

// The app (tablet and phone, Spec 16 section 15): below 700 pt a bottom tab bar, from 700 a side rail
// with list and detail, from 1 100 a chat panel on the right. The width decides, not the device.

export interface Destination {
  id: string;
  label: string;
  icon: IconName;
  /** A count on the destination ("3", "99+"): something in it waits for the person. */
  badge?: string | undefined;
  /** What the count counts, read after it ("unread alerts, worst critical"): a badge is never a number alone. */
  badgeLabel?: string | undefined;
  /** The colour of the count: the worst severity it stands for. Danger unless said otherwise. */
  badgeTone?: BadgeTone | undefined;
}

export type BadgeTone = "info" | "warning" | "danger" | "muted";

export interface AppShellProps {
  destinations: Destination[];
  /** The destination the open view belongs to; null for a page of the system menu. */
  active: string | null;
  onNavigate: (id: string) => void;
  /** The system menu's button: first on a phone's bar, at the bottom of a tablet's rail. */
  menu: ReactNode;
  /** The views of the open destination, as a row at the top. */
  views?: { label: string; links: ViewLink[] } | undefined;
  /** The screen draws the views under its own large title, so the shell has no row for them. */
  viewsUnderTitle?: boolean | undefined;
  /** The paired PC, for the line under a large title. */
  host?: ShellSlots["host"] | undefined;
  /** The connection banner of Spec 30 section 6.6, at the top. */
  banner?: ReactNode | undefined;
  /** The chat side panel, shown from 1 100 pt when it is open. */
  chatPanel?: ReactNode | undefined;
  /** The bell of the alerts at the bottom of the side rail, above the menu (tablet); a phone has it in its Home
   * header instead. */
  bell?: ReactNode | undefined;
  children: ReactNode;
}

export function AppShell({ destinations, active, onNavigate, menu, views, viewsUnderTitle = false, host, banner, chatPanel, bell, children }: AppShellProps) {
  const width = useViewportWidth();
  const widthClass: WidthClass = widthClassOf(width);
  const phone = widthClass === "phone";
  const items = destinations.map((destination) => (
    <li key={destination.id} className={css.navItem}>
      <button
        type="button"
        className={css.navButton}
        data-active={destination.id === active || undefined}
        aria-current={destination.id === active ? "page" : undefined}
        onClick={() => onNavigate(destination.id)}
      >
        <span className={css.navIcon}>
          <Icon name={destination.icon} size={24} />
        </span>
        <span className={css.navLabel}>{destination.label}</span>
        {destination.badge ? (
          <>
            {" "}
            <span className={css.navBadge} data-tone={destination.badgeTone}>{destination.badge}</span>
            {" "}
            {destination.badgeLabel ? <span className={css.hidden}>{destination.badgeLabel}</span> : null}
          </>
        ) : null}
      </button>
    </li>
  ));
  const row = views ? (
    <nav className={css.views} data-under={viewsUnderTitle || undefined} aria-label={views.label}>
      <ul className={css.viewList}>
        {views.links.map((link) => (
          <li key={link.id}>
            <NavLink className={css.viewLink} href={link.href} onPress={link.onPress} current={link.current}>
              <span>{link.label}</span>
              {link.count ? (
                <>
                  {" "}
                  <span className={css.viewCount} data-tone={link.count.tone}>
                    {link.count.label}{" "}
                    <span className={css.hidden}>{link.count.hint}</span>
                  </span>
                </>
              ) : null}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  ) : null;
  return (
    <DeviceProvider value={{ platform: "app", widthClass }}>
      <div className={css.app} data-width={widthClass} data-platform="app" data-views={views && !viewsUnderTitle ? "" : undefined}>
        {phone ? null : (
          <nav className={css.sideRail} aria-label="Main navigation">
            <ul className={css.navList}>{items}</ul>
            <div className={css.railFoot}>
              {bell ? <div className={css.railBell}>{bell}</div> : null}
              {menu}
            </div>
          </nav>
        )}
        <div className={css.column}>
          {banner}
          {row && !viewsUnderTitle ? row : null}
          <div className={css.content}>
            <ShellSlotsProvider value={{ views: viewsUnderTitle ? row : undefined, host }}>{children}</ShellSlotsProvider>
          </div>
          {phone ? (
            <nav className={css.tabBar} aria-label="Main navigation">
              <ul className={css.navList} data-direction="row">
                <li className={css.navItem}>{menu}</li>
                {items}
              </ul>
            </nav>
          ) : null}
        </div>
        {widthClass === "tabletWide" && chatPanel ? <aside className={css.chatPanel} aria-label="Chat">{chatPanel}</aside> : null}
      </div>
    </DeviceProvider>
  );
}

export interface ListDetailProps {
  list: ReactNode;
  /** The selected item's detail. On a phone the detail replaces the list; on a tablet it sits beside it. */
  detail?: ReactNode | undefined;
  /** A line that stands in for the detail when nothing is selected (tablet only). */
  placeholder?: ReactNode | undefined;
  widthClass: WidthClass;
}

export function ListDetail({ list, detail, placeholder, widthClass }: ListDetailProps) {
  if (widthClass === "phone") {
    return <>{detail ?? list}</>;
  }
  return (
    <div className={css.listDetail}>
      <div className={css.listPane}>{list}</div>
      <div className={css.detailPane}>{detail ?? placeholder}</div>
    </div>
  );
}

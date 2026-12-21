import type { ReactNode } from "react";
import css from "./appshell.module.css";
import { DeviceProvider, ShellSlotsProvider, useViewportWidth, widthClassOf, type ShellSlots, type WidthClass } from "./device";
import { Icon, type IconName } from "./icons";

// The app (tablet and phone): only two places, Chat and Agents. Below 700 pt a bottom tab bar, from 700 a side rail.
// The width decides, not the device. The system menu (theme, language) is one small button at the end of the bar or
// the foot of the rail; it is not a tab.

export interface Destination {
  id: string;
  label: string;
  icon: IconName;
}

export interface AppShellProps {
  destinations: Destination[];
  /** The destination the open view belongs to. */
  active: string | null;
  onNavigate: (id: string) => void;
  /** The system menu's button: the last item of a phone's bar, the foot of a tablet's rail. */
  menu: ReactNode;
  /** The paired PC, for the line under a large title. */
  host?: ShellSlots["host"] | undefined;
  /** The connection banner, at the top. */
  banner?: ReactNode | undefined;
  children: ReactNode;
}

export function AppShell({ destinations, active, onNavigate, menu, host, banner, children }: AppShellProps) {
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
      </button>
    </li>
  ));
  return (
    <DeviceProvider value={{ platform: "app", widthClass }}>
      <div className={css.app} data-width={widthClass} data-platform="app">
        {phone ? null : (
          <nav className={css.sideRail} aria-label="Main navigation">
            <ul className={css.navList}>{items}</ul>
            <div className={css.railFoot}>{menu}</div>
          </nav>
        )}
        <div className={css.column}>
          {banner}
          <div className={css.content}>
            <ShellSlotsProvider value={{ views: undefined, host }}>{children}</ShellSlotsProvider>
          </div>
          {phone ? (
            <nav className={css.tabBar} aria-label="Main navigation">
              <ul className={css.navList} data-direction="row">
                {items}
                <li className={css.menuItem}>{menu}</li>
              </ul>
            </nav>
          ) : null}
        </div>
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

/** The colour of a count on a destination; the app's two destinations carry none now, the type stays for its users. */
export type BadgeTone = "info" | "warning" | "danger" | "muted";

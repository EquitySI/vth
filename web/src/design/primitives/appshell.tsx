import type { ReactNode } from "react";
import css from "./appshell.module.css";
import { DeviceProvider, ShellSlotsProvider, useViewportWidth, widthClassOf, type ShellSlots, type WidthClass } from "./device";
import { Icon, type IconName } from "./icons";

// The app (tablet and phone): its places in the person's own order. Below 700 pt a bottom tab bar with the first few and
// More; from 700 a side rail with all of them, the ones the bar has no room for under a line, and Arrange at its foot. The
// width decides which, not the device.

export interface Destination {
  id: string;
  label: string;
  icon: IconName;
}

export interface AppShellProps {
  /** In the bar of a phone, and first in a tablet's rail. */
  destinations: readonly Destination[];
  /** Under More on a phone, below the line of a tablet's rail. */
  more?: readonly Destination[] | undefined;
  /** The destination the open view belongs to. */
  active: string | null;
  onNavigate: (id: string) => void;
  /** Opens every place in one list, where they are put in order. */
  onMore: () => void;
  /** The paired PC, for the line under a large title. */
  host?: ShellSlots["host"] | undefined;
  /** The connection banner, at the top. */
  banner?: ReactNode | undefined;
  /** A sheet of the shell's own, over the screen. */
  sheet?: ReactNode | undefined;
  children: ReactNode;
}

function NavButton({ icon, label, active, current, onPress }: { icon: IconName; label: string; active: boolean; current: "page" | "true"; onPress: () => void }) {
  return (
    <button type="button" className={css.navButton} data-active={active || undefined} aria-current={active ? current : undefined} onClick={onPress}>
      <span className={css.navIcon}>
        <Icon name={icon} size={24} />
      </span>
      <span className={css.navLabel}>{label}</span>
    </button>
  );
}

export function AppShell({ destinations, more = [], active, onNavigate, onMore, host, banner, sheet, children }: AppShellProps) {
  const width = useViewportWidth();
  const widthClass: WidthClass = widthClassOf(width);
  const phone = widthClass === "phone";
  const item = (destination: Destination) => (
    <li key={destination.id} className={css.navItem}>
      <NavButton icon={destination.icon} label={destination.label} active={destination.id === active} current="page" onPress={() => onNavigate(destination.id)} />
    </li>
  );
  return (
    <DeviceProvider value={{ platform: "app", widthClass }}>
      <div className={css.app} data-width={widthClass} data-platform="app">
        {phone ? null : (
          <nav className={css.sideRail} aria-label="Main navigation">
            <div className={css.railPlaces}>
              <ul className={css.navList}>{destinations.map(item)}</ul>
              {more.length > 0 ? (
                <ul className={css.navList} data-more="">
                  {more.map(item)}
                </ul>
              ) : null}
            </div>
            <div className={css.railFoot}>
              <NavButton icon="sliders" label="Arrange" active={false} current="true" onPress={onMore} />
            </div>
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
                {destinations.map(item)}
                <li className={css.navItem}>
                  <NavButton icon="more" label="More" active={more.some((destination) => destination.id === active)} current="true" onPress={onMore} />
                </li>
              </ul>
            </nav>
          ) : null}
        </div>
        {sheet}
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

import type { ReactNode } from "react";
import type { Severity } from "../../design/contract/alerts";
import type { ShellView } from "../../design/contract/workspace";
import { AlertBell, AppShell, Menu, Notice, useLang, useViewportWidth, widthClassOf, type BadgeTone, type Destination, type ViewLink } from "../../design/primitives";
import { SECTIONS, pathOf, placeOf, type Place, type SectionId } from "../workspace/places";
import { systemMenu, systemPick, type ThemeChoice } from "../workspace/systemMenu";

// S-02: the app shell (Spec 16 section 15, Spec 30 section 6.6): Menu, Home, Research, Live and Bots in a tab bar
// on a phone or a side rail on a tablet, the views of the open one in a row at the top (Home has none), the chat
// panel from 1 100 pt and the connection banner above the content.

export type Connection = "checking" | "connected" | "reconnecting" | "unreachable" | "offline";

/** The unread alerts as the app shows them (Spec 30 section 14.9): null while the PC answers FORBIDDEN_COMMAND, and
 * the bell is hidden with it. */
export interface ShellAlerts {
  unread: number;
  worst: Severity | null;
}

/** A count as a badge shows it: 99+ above ninety-nine. */
export function badgeText(count: number): string {
  return count > 99 ? "99+" : String(count);
}

const SEVERITY_TONE: Record<Severity, BadgeTone> = { info: "info", warning: "warning", critical: "danger" };

/** The unread alerts as a badge: in the colour of the worst severity; quiet and named so while the connection is
 * down. None at 0, or on a PC without alerts. */
export function alertsBadge(alerts: ShellAlerts | null, dimmed: boolean): Pick<Destination, "badge" | "badgeLabel" | "badgeTone"> {
  if (!alerts || alerts.unread <= 0) {
    return {};
  }
  return {
    badge: badgeText(alerts.unread),
    badgeLabel: `unread alerts${alerts.worst ? `, worst ${alerts.worst}` : ""}${dimmed ? ", last count" : ""}`,
    badgeTone: dimmed ? "muted" : alerts.worst ? SEVERITY_TONE[alerts.worst] : "info",
  };
}

export function appDestinations(alerts: ShellAlerts | null, dimmed = false): Destination[] {
  return [
    { id: "home", label: "Home", icon: "home", ...alertsBadge(alerts, dimmed) },
    { id: "research", label: "Research", icon: "flask" },
    { id: "live", label: "Live", icon: "zap" },
    { id: "bots", label: "Bots", icon: "bot" },
  ];
}

const PC_VIEWS = ["optimize", "profiles", "strategies"];

export type AppSection = "home" | "research" | "live" | "bots" | "system";

/** The app's four destinations: the PC's Schedules sit under Bots. */
const APP_SECTION: Record<SectionId, AppSection> = { home: "home", research: "research", live: "live", bots: "bots", schedules: "bots", system: "system" };

const view = (section: SectionId, id: string): Place[] => SECTIONS[section].views.filter((item) => item.id === id);

/** Home has no row. Of Live trading's views, Orders, Positions and Logs are for the PC and Alerts opens from the
 * bell and from Home's alerts figure. */
const APP_VIEWS: Record<Exclude<AppSection, "system">, readonly Place[]> = {
  home: [],
  research: SECTIONS.research.views,
  live: [...view("live", "live"), ...view("live", "paper"), ...view("live", "accounts")],
  // The runs board of Schedules is not on the phone (Spec 30 section 6.10): its view is left out.
  bots: [...view("bots", "bots").map((item) => ({ ...item, label: "Bots" })), ...view("bots", "chat")],
};

/** What the app has of a destination's views (Spec 16 section 12.2): Optimize, Profiles and Strategies are for
 * the PC, and Accounts appears only when an account exists, as built. A page of the system menu has no row. */
export function appViews(section: AppSection, hasAccount: boolean): Place[] {
  if (section === "system") {
    return [];
  }
  return APP_VIEWS[section].filter((view) => !PC_VIEWS.includes(view.id) && (view.id !== "accounts" || hasAccount));
}

/** The word and dot beside the PC's name under a large title. */
const HOST_STATE = {
  checking: { word: "Checking", tone: "muted" },
  connected: { word: "Connected", tone: "success" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: { word: "Unreachable", tone: "danger" },
  offline: { word: "Offline", tone: "danger" },
} as const;

export interface AppShellViewProps {
  /** The open address, without the prototype's own parameters. */
  address: string;
  href?: ((address: string) => string) | undefined;
  onOpen: (address: string) => void;
  connection: Connection;
  serverName: string;
  host: string;
  onRetry: () => void;
  /** An account exists, and how many need to sign in. */
  hasAccount: boolean;
  needsAuth: number;
  /** The unread alerts; null hides the bell (the PC has no alerts). */
  alerts: ShellAlerts | null;
  /** The connection is down: the bell and the badges show the last counts, quiet. */
  alertsDimmed?: boolean | undefined;
  /** What the system menu names: the PC, its version and an update. */
  shell: ShellView | null;
  theme: ThemeChoice;
  onTheme: (theme: ThemeChoice) => void;
  /** Where a tab opens when it is pressed, where that is not the first of its views (the app's tabs are screens of
   * their own, which list today's screens). */
  tabs?: Partial<Record<AppSection, string>> | undefined;
  /** The open page draws the tab's views under its large title itself (Screen `views`); otherwise the shell draws the
   * row at the top. Left out: the design's rule, which suits the screens the design draws. */
  viewsUnder?: boolean | undefined;
  /** The connection banner of the shell; `null` leaves it to the caller. */
  banner?: ReactNode | undefined;
  /** The system menu open from the start: the gallery draws it so. */
  menuOpen?: boolean | undefined;
  /** A new value opens the menu again, open (the address /menu asks for it). */
  menuKey?: number | undefined;
  /** The chat side panel, from 1 100 pt. */
  chatPanel?: ReactNode;
  children: ReactNode;
}

function banner(connection: Connection, serverName: string, host: string, onRetry: () => void) {
  switch (connection) {
    case "reconnecting":
      return <Notice banner tone="warning" icon="refresh" title={`Reconnecting to ${serverName}...`} />;
    case "unreachable":
      return (
        <Notice
          banner
          tone="danger"
          icon="wifiOff"
          title={`Cannot reach ${serverName} at ${host}`}
          action={{ label: "Retry", onPress: onRetry }}
        />
      );
    case "offline":
      return <Notice banner tone="warning" icon="wifiOff" title="No network on this phone" />;
    default:
      return null;
  }
}

export function AppShellView(props: AppShellViewProps) {
  const { address, alerts, alertsDimmed = false, hasAccount, needsAuth, onOpen } = props;
  const href = props.href ?? ((to: string) => to);
  const path = pathOf(address);
  const place = placeOf(address);
  // Alerts is Home's: it opens from the bell and from Home's figure, so it marks Home and has no row of views.
  const section = place.view === "alerts" ? "home" : APP_SECTION[place.section];
  const { lang, setLang } = useLang();
  const menu = systemMenu(props.shell, props.theme, lang, "app");
  const countOf = (view: string): ViewLink["count"] =>
    view === "accounts" && needsAuth > 0 ? { label: String(needsAuth), hint: "needs sign-in", tone: "warning" } : undefined;
  const views = appViews(section, hasAccount);
  // A tab's own pages draw its views under their large title. A page opened from one has its way back on a phone; a
  // tablet has none there, so it keeps the row at the top.
  const phone = widthClassOf(useViewportWidth()) === "phone";
  const under = props.viewsUnder ?? (section === "bots" || ((section === "research" || section === "live") && (phone || views.some((view) => view.address === path))));
  return (
    <AppShell
      destinations={appDestinations(alerts, alertsDimmed)}
      active={section === "system" ? null : section}
      onNavigate={(id) => onOpen(props.tabs?.[id as AppSection] ?? SECTIONS[id as SectionId].address)}
      menu={
        <Menu
          key={props.menuKey}
          label="Menu"
          icon="menu"
          look="tab"
          side="top"
          header={menu.header}
          groups={menu.groups}
          badge={menu.badge}
          defaultOpen={props.menuOpen}
          onPick={(id) => {
            const pick = systemPick(id);
            if (pick?.type === "open") {
              onOpen(pick.address);
            } else if (pick?.type === "theme") {
              props.onTheme(pick.theme);
            } else if (pick?.type === "language") {
              setLang(pick.lang);
            }
          }}
        />
      }
      views={
        views.length > 0
          ? {
              label: `${SECTIONS[section].label} views`,
              links: views.map((view) => ({
                id: view.id,
                label: view.label,
                current: place.view !== view.id ? (false as const) : path === view.address ? ("page" as const) : ("true" as const),
                count: countOf(view.id),
                href: href(view.address),
                onPress: () => onOpen(view.address),
              })),
            }
          : undefined
      }
      viewsUnderTitle={under}
      host={{ name: props.serverName, ...HOST_STATE[props.connection] }}
      banner={props.banner === undefined ? banner(props.connection, props.serverName, props.host, props.onRetry) : props.banner}
      chatPanel={props.chatPanel}
      bell={alerts ? <AlertBell unread={alerts.unread} worst={alerts.worst} dimmed={alertsDimmed} onPress={() => onOpen("/alerts")} /> : undefined}
    >
      {props.children}
    </AppShell>
  );
}

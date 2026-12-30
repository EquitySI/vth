import type { ReactNode } from "react";
import type { Alert, Severity } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";
import type { JobRow, ShellFailures, ShellView, SidebarBot as Bot } from "../../design/contract/workspace";
import {
  BarCopy,
  BarGroup,
  BarGroupText,
  BarLink,
  BarNote,
  BarToggle,
  Button,
  MainChip,
  MainOnlyNote,
  Menu,
  Notice,
  Popover,
  Sidebar,
  SidebarAgent,
  SidebarAgents,
  SidebarBlock,
  SidebarLink,
  SidebarMore,
  SidebarNote,
  Skeleton,
  ToastStack,
  TopBar,
  WindowFrame,
  Workspace,
  periodOfAddress,
  withPeriod,
  type SectionNav,
  type ToastItem,
  useLang,
} from "../../design/primitives";
import { layout } from "../../design/tokens/tokens";
import { SEVERITY_ICON, SEVERITY_WORD } from "../alerts/format";
import { artOf } from "../bots/agentsData";
import { useNow } from "../shared/clock";
import { JobsList } from "./JobsList";
import { linkBackToast, linkBanner, linkBlocked, linkChip, type ShellLink, type ShellNode } from "./mainLink";
import { PERIOD_VIEWS, PICKER_VIEWS, pathOf, placeOf, tabsOf, type SectionId, type Sections } from "./places";
import {
  AGENT_SORTS,
  SIDEBAR_STEP,
  agentAddress,
  agentsOf,
  botLine,
  botMeta,
  botState,
  entryMark,
  markedAgent,
  sectionOpen,
  sidebarShown,
  type SidebarAction,
  type SidebarModel,
} from "./sidebar";
import { systemMenu, systemPick, type ReviewAid, type ThemeChoice } from "./systemMenu";
import { moreLine } from "./toasts";
import { jobsButton, paperState, trading, tradingText, viewCount } from "./topbar";

// S-01: the workspace shell (Spec 16 section 14, as UX-08c, UX11-16 and UX11-17 changed it): the left bar with Home,
// Research, Live, Schedules and Agents (the list of agents), the installed plugins and the system menu at its foot; a top
// bar with the state of the PC; and one view, whose page draws the tabs of its section under its title. A pure view of
// the shell's data. The top bar starts with the main chip; while the main does not answer (UX11-25) a banner says so on
// every page, the page is its last copy drawn grey and its actions are off with the reason.

const SORT_WORD: Record<(typeof AGENT_SORTS)[number], string> = { manual: "Manual", recent: "Recent", name: "Name" };

export interface WorkspaceViewProps {
  /** The open address: path and query, without the prototype's own parameters. */
  address: string;
  /** Names the view, so that another one starts at its top; the address when left out. */
  viewKey?: string | undefined;
  /** An address as a link carries it. */
  href?: ((address: string) => string) | undefined;
  shell: ScreenState<ShellView>;
  failures?: ShellFailures | undefined;
  /** The alerts' count is read from its own store and has not answered yet. */
  alertsChecking?: boolean | undefined;
  bots: ScreenState<Bot[]>;
  /** The answer of the address's Copy button drawn from the start: the gallery draws it so. */
  copyAnswer?: "copied" | "failed" | undefined;
  /** The sections and their views, from the routes that have a `handle` (Spec 16 section 13.1). */
  sections: Sections;
  /** Whether the screen of a system menu page exists. */
  hasPage?: ((address: string) => boolean) | undefined;
  sidebar: SidebarModel;
  onSidebar: (action: SidebarAction) => void;
  /** Below 900 px: the sidebar is hidden until asked and opens over the page. */
  narrow: boolean;
  jobs: ScreenState<JobRow[]>;
  freshJobs?: readonly string[] | undefined;
  jobsOpen: boolean;
  onJobsOpen: (open: boolean) => void;
  onCancelJob: (id: string) => void;
  /** The list of accounts to halt open from the start: the gallery draws it so. */
  haltChoosing?: boolean | undefined;
  /** Halt was pressed for an account: the shell asks first with the halt sheet (Spec 16 section 18.19). */
  onHaltAsk: (key: string) => void;
  /** The account that was just halted: a toast says so until it is dismissed. */
  halted?: string | null | undefined;
  onDismissHalted?: (() => void) | undefined;
  /** The top bar's place for the alerts bell: empty until the package that builds Alerts fills it. */
  topBarAlerts?: ReactNode;
  /** The toasts of new warning and critical alerts (Spec 16 section 18.34): at most three, and how many more. */
  toasts?: { alerts: readonly Alert[]; more: number; onOpen: (alert: Alert) => void; onDismiss: (id: string) => void } | undefined;
  /** The installed JS plugins, under Agents: their own list, given the left bar's links. */
  plugins?: ((link: (to: string) => { href: string; onPress: () => void }) => ReactNode) | undefined;
  /** The period picker of the Research views that have one, at the end of their page's actions. */
  periodPicker?: ReactNode;
  dock?: ReactNode;
  dockOpen: boolean;
  dockBusy?: boolean | undefined;
  onToggleDock: () => void;
  /** A press on an agent's row, besides opening its page. */
  onBot?: ((id: string) => void) | undefined;
  /** The width the viewer gave the dock beside the page, and its edge moved; the default when left out. */
  dockWidth?: number | undefined;
  onDockWidth?: ((width: number) => void) | undefined;
  /** The dock fills the page area; Escape (or its Restore button) ends it. */
  dockMaximized?: boolean | undefined;
  onDockRestore?: (() => void) | undefined;
  /** The system menu open from the start: the gallery draws it so. */
  menuOpen?: boolean | undefined;
  onTheme: (theme: ThemeChoice) => void;
  /** The design review's switches, in the system menu. */
  review?: ReviewAid | undefined;
  onOpen: (address: string) => void;
  onPalette: () => void;
  /** Read the PC's state, the bots and the jobs again. */
  onRetry: () => void;
  /** A window narrower than the screen: the gallery draws the narrow windows with it. */
  windowWidth?: number | undefined;
  /** Who looks and the link to the main (UX11-25): the chip, the banner and the actions that need the main. */
  node?: ShellNode | null | undefined;
  /** Dial the main now: Retry on the banner while it does not answer. */
  onLinkRetry?: (() => void) | undefined;
  /** The main answered again: the "Connected again" toast until it is dismissed. Its Refresh reads every page again. */
  linkBack?: boolean | undefined;
  onLinkBackDismiss?: (() => void) | undefined;
  onLinkRefresh?: (() => void) | undefined;
  /** Where Pair again goes for a revoked remote, and the app update for a version the main refuses. */
  onPairAgain?: (() => void) | undefined;
  onUpdateApp?: (() => void) | undefined;
  children: ReactNode;
}

/** The views of the places that never move to a worker: their page's header says "Runs on the main only". */
const MAIN_ONLY: Partial<Record<SectionId, readonly string[]>> = {
  live: ["live", "accounts", "connectors", "orders", "positions", "logs"],
  schedules: ["schedules", "runs"],
};

/** The section's tabs with the main-only note at the end of the actions of the pages that run on the main only. */
export function withMainOnly(nav: SectionNav): SectionNav {
  const views = MAIN_ONLY[nav.section as SectionId];
  return views && !nav.trailing ? { ...nav, trailing: { views, node: <MainOnlyNote /> } } : nav;
}

const TOAST_TONE: Record<Severity, ToastItem["tone"]> = { info: "info", warning: "warning", critical: "danger" };

/** The toasts of the alerts as the stack draws them: severity word and icon, the subject, the message, Open. */
export function toastItems(
  alerts: readonly Alert[],
  onOpen: (alert: Alert) => void,
  onDismiss: (id: string) => void,
): ToastItem[] {
  return alerts.map((alert) => ({
    id: alert.id,
    tone: TOAST_TONE[alert.severity],
    icon: SEVERITY_ICON[alert.severity],
    title: `${SEVERITY_WORD[alert.severity]}: ${alert.subject}`,
    text: alert.message,
    actionLabel: "Open",
    onAction: () => onOpen(alert),
    onDismiss: () => onDismiss(alert.id),
  }));
}

function haltedToast(key: string, onOpen: (address: string) => void, onDismiss: () => void): ToastItem {
  return {
    id: `halted:${key}`,
    tone: "warning",
    icon: "halt",
    title: `Halted: ${key}`,
    text: "New orders stop until someone resumes it on the PC. Orders already open stay on the book.",
    actionLabel: "Open",
    onAction: () => onOpen(`/live/accounts?account=${encodeURIComponent(key)}`),
    onDismiss,
  };
}

/** The tabs of the section an address belongs to, as the pages draw them under their title: one link per view, the open
 * one marked, a detail marking its list's. Home and System have none. A tab of a view that has the period keeps it in its
 * address, and the views that have the picker get it at the end of their page's actions. */
export function navOf(
  sections: Sections,
  place: { section: SectionId; view: string | null },
  path: string,
  data: ShellView | null,
  link: (address: string) => { href: string; onPress: () => void },
  period?: { address: string; picker: ReactNode } | undefined,
): SectionNav {
  const { section, view } = place;
  const research = section === "research" && period !== undefined;
  const value = period ? periodOfAddress(period.address) : null;
  const tabs = tabsOf(sections, section).map((tab) => {
    const to = research && value && PERIOD_VIEWS.includes(tab.id) ? withPeriod(tab.address, value) : tab.address;
    return {
      id: tab.id,
      label: tab.label,
      current: view !== tab.id ? (false as const) : path === tab.address ? ("page" as const) : ("true" as const),
      count: viewCount(tab.id, data),
      ...link(to),
    };
  });
  return {
    section,
    view,
    label: `${sections[section].label} views`,
    ...(research && period.picker ? { trailing: { views: PICKER_VIEWS, node: period.picker } } : {}),
    tabs,
  };
}

/** The chat itself: the Chat page, and the Sessions tab of an agent's page (the same chat, narrowed to the agent). The
 * dock is neither drawn nor offered there. */
export function onChatPage(address: string): boolean {
  const path = pathOf(address);
  return path === "/chat" || (/^\/agents\/[^/]+$/.test(path) && new URLSearchParams(address.split("?")[1] ?? "").get("tab") === "sessions");
}

export function WorkspaceView(props: WorkspaceViewProps) {
  const { address, shell, failures = {}, bots, sidebar, onSidebar, narrow, sections } = props;
  const now = useNow();
  const { lang, setLang } = useLang();
  const data = shell.data;
  const href = props.href ?? ((to: string) => to);
  const path = pathOf(address);
  const place = placeOf(sections, address);
  const shown = sidebarShown(sidebar, narrow);
  // A press in the sidebar that lies over the page puts it away, so the page can be seen.
  const open = (to: string) => {
    if (narrow) {
      onSidebar({ type: "close-over" });
    }
    props.onOpen(to);
  };
  const link = (to: string) => ({ href: href(to), onPress: () => open(to) });
  const plain = (to: string) => ({ href: href(to), onPress: () => props.onOpen(to) });

  const entry = (section: Exclude<SectionId, "agents">, icon: "home" | "flask" | "zap" | "calendar") => (
    <SidebarLink
      icon={icon}
      label={sections[section].label}
      current={entryMark(place, path, section, sections[section].address)}
      {...link(sections[section].address)}
    />
  );
  const agentsOpen = sectionOpen(sidebar, "agents");
  const markedId = markedAgent(address, bots.data ?? []);
  // The tabs of the open address's section, for the page to draw under its title; none on the chat itself.
  const nav = path === "/chat" ? null : withMainOnly(navOf(sections, place, path, data, link, { address, picker: props.periodPicker }));
  const node = props.node ?? null;
  const mainLink = node && node.link.state !== "connected" ? node.link : null;
  const blocked = node ? linkBlocked(node.link, node.role) : null;

  const menu = systemMenu(data, data?.theme ?? "auto", lang, "pc", props.review, props.hasPage);
  const agents = agentsOf(bots.data ?? [], sidebar);
  const offline = (data !== null && !data.server.ok) || failures.server !== undefined;
  const jobs = jobsButton(data, failures.jobs);
  const paper = paperState(data, failures.paper);
  const accounts = data?.accounts ?? [];
  const live = trading(accounts);
  const halted = data?.live.halted ?? 0;
  const onChat = onChatPage(address);

  const side = shown ? (
    <Sidebar
      productName="Vector Trading"
      width={sidebar.width}
      min={layout.sidebarMin}
      max={layout.sidebarMax}
      step={SIDEBAR_STEP}
      onWidth={(width) => onSidebar({ type: "width", width })}
      onHide={() => onSidebar({ type: "toggle", narrow })}
      over={narrow}
      plugins={props.plugins?.(link)}
      foot={
        <Menu
          label="System"
          icon="settings"
          look="row"
          side="top"
          header={menu.header}
          groups={menu.groups}
          badge={menu.badge}
          defaultOpen={props.menuOpen}
          onPick={(id) => {
            const pick = systemPick(id);
            if (pick?.type === "open") {
              open(pick.address);
            } else if (pick?.type === "theme") {
              props.onTheme(pick.theme);
            } else if (pick?.type === "language") {
              setLang(pick.lang);
            } else if (pick?.type === "slow") {
              props.review?.onSlow(!props.review.slow);
            } else if (pick?.type === "palette") {
              props.onPalette();
            }
          }}
        />
      }
    >
      {entry("home", "home")}
      {entry("research", "flask")}
      {entry("live", "zap")}
      {entry("schedules", "calendar")}
      <SidebarAgents
        title={sections.agents.label}
        icon="bot"
        current={entryMark(place, path, "agents", sections.agents.address)}
        {...link(sections.agents.address)}
        open={agentsOpen}
        onToggle={() => onSidebar({ type: "section", id: "agents", open: !agentsOpen })}
        search={{ text: sidebar.search, label: "Search agents", onSearch: (text) => onSidebar({ type: "search", text }) }}
        filter={
          <Menu
            label="Filter agents"
            icon="sliders"
            iconOnly
            look="ghost"
            align="start"
            groups={[
              { id: "sort", label: "Sort by", items: AGENT_SORTS.map((sort) => ({ id: `sort:${sort}`, label: SORT_WORD[sort], checked: sidebar.sort === sort })) },
              {
                id: "hide",
                label: "Filters",
                items: [
                  { id: "hide:off", label: "Hide off agents", checked: sidebar.hideOff },
                  { id: "hide:paused", label: "Hide paused agents", checked: sidebar.hidePaused },
                ],
              },
            ]}
            onPick={(id) => {
              if (id === "hide:off") {
                onSidebar({ type: "hide", which: "off", on: !sidebar.hideOff });
              } else if (id === "hide:paused") {
                onSidebar({ type: "hide", which: "paused", on: !sidebar.hidePaused });
              } else {
                const sort = AGENT_SORTS.find((one) => id === `sort:${one}`);
                if (sort) {
                  onSidebar({ type: "sort", sort });
                }
              }
            }}
          />
        }
        add={{ label: "New agent", ...link("/agents?new=1") }}
      >
        {bots.status === "loading" ? (
          <SidebarBlock>
            <Skeleton label="Loading agents" rows={4} slow={bots.slow} />
          </SidebarBlock>
        ) : !bots.data ? (
          <SidebarBlock>
            <Notice tone="danger" title="Agents did not load" action={{ label: "Try again", onPress: props.onRetry }}>
              {bots.error?.message ?? "The agents list did not answer."}
            </Notice>
          </SidebarBlock>
        ) : (
          <>
            {agents.rows.map((bot) => {
              const target = link(agentAddress(bot.id));
              return (
                <SidebarAgent
                  key={bot.id}
                  href={target.href}
                  onPress={() => {
                    target.onPress();
                    props.onBot?.(bot.id);
                  }}
                  name={bot.name}
                  line={botLine(bot)}
                  meta={botMeta(bot, now)}
                  status={botState(bot)}
                  art={bot.avatar ? artOf(bot.name, bot.avatar) : undefined}
                  src={bot.picture}
                  current={markedId === bot.id}
                />
              );
            })}
            {agents.more > 0 ? <SidebarMore label={`Show ${Math.min(agents.more, 50)} more agents`} onPress={() => onSidebar({ type: "more-bots" })} /> : null}
            {agents.rows.length === 0 ? (
              <SidebarNote>{sidebar.search || sidebar.hideOff || sidebar.hidePaused ? "No agent matches" : "No agents yet"}</SidebarNote>
            ) : null}
          </>
        )}
      </SidebarAgents>
    </Sidebar>
  ) : undefined;

  const bar = (
    <TopBar
      onShowSidebar={shown && !narrow ? undefined : () => onSidebar({ type: "toggle", narrow })}
      lead={
        node ? (
          <MainChip
            role={node.role}
            mainName={node.main_name}
            workers={node.workers}
            linked={node.link.state === "connected"}
            link={linkChip(node.link)}
            title={node.role === "main" ? "This machine is the main: it holds the accounts, the keys and the workers." : `A remote of ${node.main_name}: it sees and starts work through the main and holds no accounts, keys or workers.`}
            {...plain("/workers")}
          />
        ) : undefined
      }
    >
      <BarCopy key={address} label="Copy address" value={address} defaultAnswer={props.copyAnswer} />
      {offline ? <BarNote icon="wifiOff" text="Offline" tone="danger" title={failures.server ?? "The server does not answer"} /> : null}
      <Popover
        label={jobs.label}
        icon="terminal"
        text="Jobs"
        value={jobs.value}
        title="Jobs"
        open={props.jobsOpen}
        onOpenChange={props.onJobsOpen}
      >
        <JobsList state={props.jobs} fresh={props.freshJobs} onOpen={props.onOpen} onCancel={props.onCancelJob} onRetry={props.onRetry} />
      </Popover>
      {paper ? <BarLink icon="paper" text={paper.text} short={paper.short} tone={paper.tone} title={paper.title} {...plain("/research/runs?kind=paper")} /> : null}
      {failures.live ? (
        <BarLink icon="zap" text="Accounts -" short="-" tone="warning" title={`Accounts -, not available: ${failures.live}`} {...plain("/live/accounts")} />
      ) : live.length > 0 ? (
        <BarGroup label="Live trading">
          <BarGroupText>{tradingText(live)}</BarGroupText>
          {live.length === 1 && live[0] ? (
            <Button variant="danger" icon="halt" label="Halt" context={live[0].key} popup="dialog" onPress={() => props.onHaltAsk(live[0]?.key ?? "")} />
          ) : (
            <Menu
              label="Halt an account"
              text="Halt"
              icon="halt"
              look="danger"
              align="end"
              header="Choose the account to halt"
              defaultOpen={props.haltChoosing}
              groups={[
                {
                  id: "accounts",
                  items: live.map((account) => ({ id: account.key, label: account.key, hint: account.environment === "LIVE" ? "Live" : "Sandbox" })),
                },
              ]}
              onPick={props.onHaltAsk}
            />
          )}
        </BarGroup>
      ) : halted > 0 ? (
        <BarLink icon="halt" text={`${halted} halted`} short={String(halted)} tone="danger" {...plain("/live/accounts")} />
      ) : null}
      {props.topBarAlerts}
      {onChat ? null : (
        <BarToggle
          icon="panelRight"
          label={props.dockBusy ? "Agent Dock, an agent is answering" : "Agent Dock"}
          pressed={props.dockOpen}
          busy={props.dockBusy}
          onPress={props.onToggleDock}
        />
      )}
    </TopBar>
  );

  const items = [
    ...(props.linkBack && node ? [linkBackToast(node.main_name, props.onLinkRefresh ?? props.onRetry, () => props.onLinkBackDismiss?.())] : []),
    ...(props.toasts ? toastItems(props.toasts.alerts, props.toasts.onOpen, props.toasts.onDismiss) : []),
    ...(props.halted ? [haltedToast(props.halted, props.onOpen, () => props.onDismissHalted?.())] : []),
  ];

  return (
    <WindowFrame width={props.windowWidth}>
      <Workspace
        sidebar={side}
        topBar={bar}
        blocked={blocked}
        remote={node?.role === "remote"}
        banner={
          mainLink && node ? (
            <LinkBanner link={mainLink} role={node.role} now={now} onRetry={props.onLinkRetry} onPairAgain={props.onPairAgain} onUpdateApp={props.onUpdateApp} />
          ) : offline && bots.data ? (
            <Notice tone="warning" title="The server stopped answering" action={{ label: "Try again", onPress: props.onRetry }}>
              What you see is from before it stopped. Check that vth is running on the PC.
            </Notice>
          ) : undefined
        }
        viewKey={props.viewKey ?? address}
        sectionNav={nav}
        dock={props.dockOpen && !onChat ? props.dock : undefined}
        onCloseDock={props.onToggleDock}
        dockWidth={props.dockWidth}
        onDockWidth={props.onDockWidth}
        dockMaximized={props.dockMaximized}
        onDockRestore={props.onDockRestore}
        toasts={
          props.toasts || props.halted || (props.linkBack && node) ? (
            <ToastStack label={props.linkBack ? "Notices" : "New alerts"} toasts={items} more={moreLine(props.toasts?.more ?? 0) ?? undefined} />
          ) : undefined
        }
      >
        {props.children}
      </Workspace>
    </WindowFrame>
  );
}

interface LinkBannerProps {
  link: ShellLink;
  role: ShellNode["role"];
  now: Date;
  onRetry?: (() => void) | undefined;
  onPairAgain?: (() => void) | undefined;
  onUpdateApp?: (() => void) | undefined;
}

/** The banner on every page while the main does not answer, refuses this app's version or revoked this computer. */
function LinkBanner({ link, role, now, onRetry, onPairAgain, onUpdateApp }: LinkBannerProps) {
  const banner = linkBanner(link, role, now);
  if (!banner) {
    return null;
  }
  const action =
    banner.action === "retry" && onRetry
      ? { label: "Retry", onPress: onRetry }
      : banner.action === "pair" && onPairAgain
        ? { label: "Pair again", onPress: onPairAgain }
        : banner.action === "update" && onUpdateApp
          ? { label: "Update the app", onPress: onUpdateApp }
          : undefined;
  return (
    <Notice tone={banner.tone} icon={banner.icon} title={banner.title} action={action}>
      {banner.text}
    </Notice>
  );
}

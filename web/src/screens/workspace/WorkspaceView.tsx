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
  Menu,
  Notice,
  Popover,
  SectionTabs,
  Sidebar,
  SidebarBot,
  SidebarBlock,
  SidebarLeaf,
  SidebarLink,
  SidebarMore,
  SidebarNote,
  SidebarSection,
  SidebarTree,
  Skeleton,
  ToastStack,
  TopBar,
  WindowFrame,
  Workspace,
  type ToastItem,
  useLang,
} from "../../design/primitives";
import { layout } from "../../design/tokens/tokens";
import { SEVERITY_ICON, SEVERITY_WORD } from "../alerts/format";
import { useNow } from "../shared/clock";
import { JobsList } from "./JobsList";
import { pathOf, placeOf, tabsOf, type SectionId, type Sections } from "./places";
import {
  SIDEBAR_STEP,
  ageOf,
  botMeta,
  botPageAddress,
  chatAddress,
  entryMark,
  markOf,
  scheduleAddress,
  scheduleMeta,
  sectionOpen,
  sidebarShown,
  treeOf,
  type BotNode,
  type SidebarAction,
  type SidebarMark,
  type SidebarModel,
} from "./sidebar";
import { systemMenu, systemPick, type ReviewAid, type ThemeChoice } from "./systemMenu";
import { moreLine } from "./toasts";
import { jobsButton, paperState, trading, viewCount } from "./topbar";

// S-01: the workspace shell (Spec 16 section 14, as UX-08c and UX11-16 changed it): the left bar with Home, Research,
// Live, Schedules and Agents (its tree of agents), one entry per installed plugin and the system menu at its foot; a top bar with the state
// of the PC; the tabs of the open address's section; and one view. A pure view of the shell's data.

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
  /** More of the left bar, after Agents: one entry per installed JS plugin. */
  sidebarExtra?: ((link: (to: string) => { href: string; onPress: () => void }) => ReactNode) | undefined;
  dock?: ReactNode;
  dockOpen: boolean;
  dockBusy?: boolean | undefined;
  onToggleDock: () => void;
  /** A press on a bot's name in the tree, besides opening its page. */
  onBot?: ((id: string) => void) | undefined;
  /** Pressing "New agent" opens the dialog in place; the address `/agents?new=1` stays the link. */
  onNewBot?: (() => void) | undefined;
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
  children: ReactNode;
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

interface TreeProps {
  node: BotNode;
  mark: SidebarMark;
  now: Date;
  link: (address: string) => { href: string; onPress: () => void };
  onSidebar: (action: SidebarAction) => void;
  /** A press on a bot's name: it opens its page, and the shell points the Bot Dock at it. */
  onBot?: ((id: string) => void) | undefined;
}

function Tree({ node, mark, now, link, onSidebar, onBot }: TreeProps) {
  const { bot, chats, schedules, open } = node;
  const target = link(botPageAddress(bot.id));
  return (
    <SidebarBot
      href={target.href}
      onPress={() => {
        target.onPress();
        onBot?.(bot.id);
      }}
      name={bot.name}
      meta={botMeta(bot, now)}
      busy={bot.busy}
      current={mark?.kind === "bot" && mark.id === bot.id}
      open={open}
      onToggle={() => onSidebar({ type: "bot", id: bot.id, open: !open })}
    >
      {chats.map((chat) => (
        <SidebarLeaf
          key={chat.id}
          {...link(chatAddress(chat.id))}
          icon={chat.home ? "home" : "message"}
          kind="Chat"
          title={chat.home ? "Home chat" : chat.title}
          meta={ageOf(chat.updated_at, now)}
          current={mark?.kind === "chat" && mark.id === chat.id}
        />
      ))}
      {node.moreChats > 0 ? <SidebarMore label={`${node.moreChats} more chats`} onPress={() => onSidebar({ type: "whole", key: `${bot.id}:chats` })} /> : null}
      {schedules.map((item) => (
        <SidebarLeaf
          key={item.id}
          {...link(scheduleAddress(bot.id, item.id))}
          icon="clock"
          kind="Schedule"
          title={item.name}
          meta={scheduleMeta(item, now)}
          current={mark?.kind === "schedule" && mark.id === `${bot.id}:${item.id}`}
        />
      ))}
      {node.moreSchedules > 0 ? (
        <SidebarMore label={`${node.moreSchedules} more schedules`} onPress={() => onSidebar({ type: "whole", key: `${bot.id}:schedules` })} />
      ) : null}
      {chats.length === 0 && schedules.length === 0 ? <SidebarNote>No chats or schedules yet</SidebarNote> : null}
    </SidebarBot>
  );
}

const onChatPage = (path: string): boolean => path === "/chat";

export function WorkspaceView(props: WorkspaceViewProps) {
  const { address, shell, failures = {}, bots, sidebar, onSidebar, narrow, sections } = props;
  const now = useNow();
  const { lang, setLang } = useLang();
  const data = shell.data;
  const href = props.href ?? ((to: string) => to);
  const path = pathOf(address);
  const place = placeOf(sections, address);
  const shown = sidebarShown(sidebar, narrow);
  const mark = markOf(address);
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
  // A bot, a chat or a schedule of the tree that is marked leaves the Agents list's entry unmarked.
  const marked = mark !== null && (bots.data ?? []).some((bot) => (mark.kind === "bot" ? bot.id === mark.id : mark.kind === "chat" && bot.chats.some((chat) => chat.id === mark.id)));
  const agentsList = sections.agents.views.find((view) => view.id === "agents");
  // The tabs of the open address's section, over the view: one link per view, the open one marked, a detail marking its list's.
  const tabs = onChatPage(path) ? [] : tabsOf(sections, place.section);
  const tabRow =
    tabs.length > 0 ? (
      <SectionTabs
        label={`${sections[place.section].label} views`}
        tabs={tabs.map((view) => ({
          id: view.id,
          label: view.label,
          current: place.view !== view.id ? false : path === view.address ? "page" : "true",
          count: viewCount(view.id, data),
          ...link(view.address),
        }))}
      />
    ) : null;

  const menu = systemMenu(data, data?.theme ?? "auto", lang, "pc", props.review, props.hasPage);
  const tree = treeOf(bots.data ?? [], sidebar);
  const offline = (data !== null && !data.server.ok) || failures.server !== undefined;
  const jobs = jobsButton(data, failures.jobs);
  const paper = paperState(data, failures.paper);
  const accounts = data?.accounts ?? [];
  const live = trading(accounts);
  const halted = data?.live.halted ?? 0;
  const onChat = onChatPage(path);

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
      pinned={props.sidebarExtra?.(link)}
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
      <SidebarSection
        icon="bot"
        title={sections.agents.label}
        open={agentsOpen}
        onToggle={() => onSidebar({ type: "section", id: "agents", open: !agentsOpen })}
        search={{ text: sidebar.search, label: "Search agents", onSearch: (text) => onSidebar({ type: "search", text }) }}
        add={{ label: "New agent", href: href("/agents?new=1"), onPress: () => (props.onNewBot ? props.onNewBot() : open("/agents?new=1")) }}
      >
        {agentsList ? (
          <SidebarLink
            label="All agents"
            current={place.section !== "agents" || place.view === "chat" || marked ? false : path === agentsList.address ? "page" : "true"}
            {...link(agentsList.address)}
          />
        ) : null}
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
          <SidebarTree>
            {tree.nodes.map((node) => (
              <Tree key={node.bot.id} node={node} mark={mark} now={now} link={link} onSidebar={onSidebar} onBot={props.onBot} />
            ))}
            {tree.more > 0 ? <SidebarMore label={`Show ${Math.min(tree.more, 50)} more agents`} onPress={() => onSidebar({ type: "more-bots" })} /> : null}
            {tree.nodes.length === 0 ? <SidebarNote>{sidebar.search ? "No agent, chat or schedule matches" : "No agents yet"}</SidebarNote> : null}
          </SidebarTree>
        )}
      </SidebarSection>
    </Sidebar>
  ) : undefined;

  const bar = (
    <TopBar onShowSidebar={shown && !narrow ? undefined : () => onSidebar({ type: "toggle", narrow })}>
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
      {paper ? <BarLink icon="paper" text={paper.text} short={paper.short} tone={paper.tone} title={paper.title} {...plain("/paper")} /> : null}
      {failures.live ? (
        <BarLink icon="zap" text="Accounts -" short="-" tone="warning" title={`Accounts -, not available: ${failures.live}`} {...plain("/live/accounts")} />
      ) : live.length > 0 ? (
        <BarGroup label="Live trading">
          <BarGroupText>{live.length === 1 ? `${live[0]?.key} live` : `${live.length} live`}</BarGroupText>
          {live.length === 1 && live[0] ? (
            <Button variant="danger" size="sm" icon="halt" label="Halt" context={live[0].key} popup="dialog" onPress={() => props.onHaltAsk(live[0]?.key ?? "")} />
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
          label={props.dockBusy ? "Bot Dock, a bot is answering" : "Bot Dock"}
          pressed={props.dockOpen}
          busy={props.dockBusy}
          onPress={props.onToggleDock}
        />
      )}
    </TopBar>
  );

  const items = [
    ...(props.toasts ? toastItems(props.toasts.alerts, props.toasts.onOpen, props.toasts.onDismiss) : []),
    ...(props.halted ? [haltedToast(props.halted, props.onOpen, () => props.onDismissHalted?.())] : []),
  ];

  return (
    <WindowFrame width={props.windowWidth}>
      <Workspace
        sidebar={side}
        topBar={bar}
        banner={
          offline && bots.data ? (
            <Notice tone="warning" title="The server stopped answering" action={{ label: "Try again", onPress: props.onRetry }}>
              What you see is from before it stopped. Check that vth is running on the PC.
            </Notice>
          ) : undefined
        }
        viewKey={props.viewKey ?? address}
        dock={props.dockOpen && !onChat ? props.dock : undefined}
        toasts={
          props.toasts || props.halted ? (
            <ToastStack label="New alerts" toasts={items} more={moreLine(props.toasts?.more ?? 0) ?? undefined} />
          ) : undefined
        }
      >
        {tabRow}
        {props.children}
      </Workspace>
    </WindowFrame>
  );
}


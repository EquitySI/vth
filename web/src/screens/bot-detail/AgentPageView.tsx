import type { ReactNode } from "react";
import type { AgentStatus } from "../../design/contract/agents";
import type { BotView } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import type { ProviderInfo } from "../../design/contract/providers";
import { Notice, Screen, Stack, Tabs, type AvatarValue, type SessionHarness, type TabOption } from "../../design/primitives";
import { DeleteBotDialog } from "../../components/bots/BotsAdmin";
import type { RenewUi } from "../bots/agents";
import { RenewDialog } from "../bots/RenewDialog";
import { PluginNeeded } from "../chat/PluginNeeded";
import type { MissingHarness } from "../chat/providers";
import { AgentAside, AgentIdentity } from "./AgentHeader";
import { AgentHome } from "./AgentHome";
import { AgentSchedules } from "./AgentLists";
import { AgentSettingsTab } from "./AgentSettingsTab";
import type { Draft } from "./agentPage";
import type { BotTab, MainTab } from "./botDetail";
import { subtitleOf } from "./format";
import { NewChats, type BotChange } from "./NewChats";
import type { AgentPageData } from "./useAgentPage";

// The agent's page on the PC (UX11-35, design agent-page): the header (avatar, harness, model, status; New session, the
// gear, "..."), what just happened, and the tabs Home, Sessions, Schedules, Skills and Settings, each in the address.

export interface AgentPcProps {
  page: AgentPageData;
  status: AgentStatus;
  avatar: AvatarValue;
  harnesses: readonly SessionHarness[];
  providers: readonly ProviderInfo[];
  /** What a harness that nothing on this PC serves needs, or null. */
  missingOf?: ((harness: string | null) => MissingHarness | null) | undefined;
  /** Go to an address of this app. */
  onNavigate?: ((address: string) => void) | undefined;
  draft: Draft | null;
  saving: boolean;
  saved: boolean;
  /** What `bots edit` refused, word for word. */
  refusal: string | null;
  onDraft: (change: Partial<Draft>) => void;
  onSave: () => void;
  onRevert: () => void;
  renew: RenewUi | null;
  /** The date the old Home is kept under. */
  until: string;
  onAskRenew: () => void;
  onConfirmRenew: () => void;
  onCloseRenew: () => void;
  deleting: boolean;
  onAskDelete: () => void;
  onCloseDelete: () => void;
  onDeleted: () => void;
  /** The agent was just made; the picture it was given was refused by `bots avatar`. */
  created: boolean;
  avatarProblem: boolean;
  onDismissCreated: () => void;
  onAvatar: (value: AvatarValue) => Promise<unknown>;
  onHarness: (harness: string) => void;
  onNewSession: (harness: string) => void;
  onChat: () => void;
  onOpenSession: (id: string) => void;
  onOpenSchedule: (id: string) => void;
  onAllSchedules: () => void;
  onTurn: (on: boolean) => void;
}

export interface AgentPageViewProps extends AgentPcProps {
  view: BotView;
  state: ScreenState<BotView>;
  tab: MainTab;
  onTab: (tab: BotTab) => void;
  /** Back to the list of the agents; none beside the list on a tablet. */
  onBack: (() => void) | undefined;
  onRetry: () => void;
  /** The chat of the agent, narrowed to its sessions: the Sessions tab. */
  sessions: ReactNode;
  skills: ReactNode;
  /** The runs of its schedules, under the Schedules table. */
  runs: ReactNode;
  /** What a change of the page refused (New session, the harness, on or off), word for word. */
  problems: readonly string[];
  /** The chats that were added while the page was open. */
  changes: readonly BotChange[];
}

/** The plugin of the agent's own harness, when nothing on this PC serves it (both widths). */
export function NeededPlugin({ view, missingOf, onNavigate }: Pick<AgentPageViewProps, "view" | "missingOf" | "onNavigate">) {
  const missing = missingOf?.(view.bot.harness.name) ?? null;
  return missing && onNavigate ? <PluginNeeded needs="This agent" missing={missing} onNavigate={onNavigate} note="Until then it cannot answer. Its chats and files stay here." /> : null;
}

export function AgentPageView(props: AgentPageViewProps) {
  const { view, page } = props;
  const { bot } = view;
  const plans = page.plans.data ?? [];
  const tabs: TabOption[] = [
    { id: "home", label: "Home" },
    { id: "sessions", label: "Sessions", count: view.sessions.length },
    { id: "schedules", label: "Schedules", ...(page.plans.data ? { count: plans.length } : {}) },
    { id: "skills", label: "Skills" },
    { id: "settings", label: "Settings" },
  ];
  const problems = [...props.problems, ...(page.problem ? [page.problem] : [])];
  const body = (() => {
    switch (props.tab) {
      case "home":
        return (
          <AgentHome
            name={bot.name}
            enabled={bot.enabled}
            needs={page.needs}
            needsState={page.needsState}
            plans={page.plans}
            sessions={view.sessions}
            running={page.running}
            onRetryNeeds={page.retryNeeds}
            onRetryPlans={page.retryPlans}
            onOpenSession={props.onOpenSession}
            onSkills={() => props.onTab("skills")}
            onRunNow={page.runNow}
            onAllSchedules={() => props.onTab("schedules")}
            onAllSessions={() => props.onTab("sessions")}
          />
        );
      case "sessions":
        return props.sessions;
      case "schedules":
        return (
          <AgentSchedules
            name={bot.name}
            enabled={bot.enabled}
            plans={page.plans}
            running={page.running}
            onRetry={page.retryPlans}
            onOpen={props.onOpenSchedule}
            onRunNow={page.runNow}
            onAllSchedules={props.onAllSchedules}
            runs={props.runs}
          />
        );
      case "skills":
        return props.skills;
      case "settings":
        return (
          <AgentSettingsTab
            bot={bot}
            avatar={props.avatar}
            onAvatar={props.onAvatar}
            draft={props.draft}
            taken={page.extras?.taken ?? []}
            providers={props.providers}
            missingOf={props.missingOf}
            onNavigate={props.onNavigate}
            saving={props.saving}
            saved={props.saved}
            refusal={props.refusal}
            onDraft={props.onDraft}
            onSave={props.onSave}
            onRevert={props.onRevert}
            onTurn={props.onTurn}
            onAskDelete={props.onAskDelete}
            onAdvanced={props.onTab}
          />
        );
    }
  })();
  const aside = (
    <AgentAside
      bot={bot}
      sessions={view.sessions}
      harnesses={props.harnesses}
      onChat={props.onChat}
      onNewSession={props.onNewSession}
      onAskRenew={props.onAskRenew}
      onOpenSession={props.onOpenSession}
      onSettings={() => props.onTab("settings")}
      onTurn={props.onTurn}
      onAskDelete={props.onAskDelete}
    />
  );
  return (
    <>
      <Screen title={bot.name} subtitle={subtitleOf(bot, page.extras?.team ?? null)} back={props.onBack ? { label: "Agents", onPress: props.onBack } : undefined} aside={aside} own>
        <Stack gap={4}>
          {props.created ? (
            <Notice tone="success" title={`${bot.name} is ready`} action={{ label: "Dismiss", onPress: props.onDismissCreated, variant: "secondary" }}>
              Say hello in its Home session, or give it a schedule from the chat.
            </Notice>
          ) : null}
          {props.avatarProblem ? (
            <Notice tone="warning" title="The picture was not kept">
              The agent was made with its generated mark. Pick the picture again with Change.
            </Notice>
          ) : null}
          {page.notice ? (
            <Notice tone="success" title={page.notice} action={{ label: "Dismiss", onPress: () => page.setNotice(null), variant: "secondary" }}>
              {`The old Home is kept as "Home until ${props.until}".`}
            </Notice>
          ) : null}
          {problems.map((problem) => (
            <Notice key={problem} tone="danger" title="That did not work" action={{ label: "Dismiss", onPress: () => page.setProblem(null), variant: "secondary" }}>
              {problem}
            </Notice>
          ))}
          {bot.enabled ? null : (
            <Notice tone="warning" title={`${bot.name} is off`} action={{ label: "Turn on", onPress: () => props.onTurn(true), variant: "secondary" }}>
              An agent that is off cannot be chatted with, and its schedules do not fire.
            </Notice>
          )}
          {props.state.stale && props.state.error ? (
            <Notice tone="warning" title="The agent could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
              {props.state.error.message}
            </Notice>
          ) : null}
          <NeededPlugin {...props} />
          <NewChats changes={props.changes} />
          {props.state.status === "empty" ? (
            <Notice tone="info" title="This agent is new">
              It has no chats, skills of its own or files yet. Start a chat with it to begin.
            </Notice>
          ) : null}
          <AgentIdentity bot={bot} status={props.status} avatar={props.avatar} harnesses={props.harnesses} onAvatar={props.onAvatar} onHarness={props.onHarness} />
          <Tabs label="Agent" tabs={tabs} active={props.tab} onSelect={(id) => props.onTab(id as BotTab)}>
            {body}
          </Tabs>
        </Stack>
      </Screen>
      {props.renew ? <RenewDialog agent={bot.name} until={props.until} phase={props.renew.phase} message={props.renew.message} onConfirm={props.onConfirmRenew} onClose={props.onCloseRenew} /> : null}
      {props.deleting ? <DeleteBotDialog bot={bot} onClose={props.onCloseDelete} onDone={props.onDeleted} /> : null}
    </>
  );
}

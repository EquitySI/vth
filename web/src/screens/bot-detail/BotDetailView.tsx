import type { BotFilesView, BotProfile, BotView, MemoryText, ProfileFileName } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import type { RunsBoard, SchedulesApi } from "../../design/contract/schedules";
import type { ReactNode } from "react";
import { Badge, Button, Code, EmptyState, Notice, Screen, Skeleton, Stack, Tabs, Text, useDevice, WideButton, type TabOption } from "../../design/primitives";
import { AgentPageView, type AgentPcProps } from "./AgentPageView";
import { NewChats, type BotChange } from "./NewChats";
import { Overview } from "./Overview";
import { SkillsSection } from "./SkillsSection";
import { BotRuns } from "../schedules/BotRuns";
import { botStatus } from "../bots/format";
import { BotSettings, type BotSettingsProps } from "./BotSettings";
import { FilesTab } from "./FilesTab";
import { MemoryTab } from "./MemoryTab";
import { AppBot } from "./AppBot";
import { ProfileTab } from "./ProfileTab";
import { MAIN_TABS, advancedTabOf, type AdvancedTab, type BotDetailUi, type BotTab, type Listing, type SettingsTab } from "./botDetail";
import { placeOf } from "./format";

// S-22: an agent's page (Spec 16 section 18.22, design agent-page and bot-detail). The loading, refused and missing states;
// on the PC the page of `AgentPageView` and, at its own address, the Advanced page (Overview, Profile, Memory, Files) with
// the settings popup that edits the profile (Spec 39 section 8). In the app: the agent read-only, as cards, with Chat.

export interface BotDetailViewProps {
  state: ScreenState<BotView>;
  /** The PC's runs card loads its own runs from these. */
  schedules: SchedulesApi;
  now: () => string;
  /** The PC loads the profile; the app does not (null). */
  profile: ScreenState<BotProfile | null>;
  /** The text of the open memory file. */
  memory: ScreenState<MemoryText | null>;
  /** The open folder of the files tab. */
  files: ScreenState<BotFilesView | null>;
  ui: BotDetailUi;
  changes?: readonly BotChange[] | undefined;
  /** A phone's way back to the list; none beside the list on a tablet. */
  onBack?: (() => void) | undefined;
  onRetry: () => void;
  /** The list of the bots, where a bot that does not exist sends the person. */
  onBots?: (() => void) | undefined;
  onRetryProfile: () => void;
  onRetryMemory: () => void;
  onRetryFiles: () => void;
  /** Open the chat of the bot: its Home when it has one. */
  onChat: () => void;
  /** `bots enable` or `bots disable`: the button is busy until the command answers and takes no second press. */
  onEnable: (enabled: boolean) => Promise<unknown>;
  /** What the command refused, word for word. */
  enableFailed?: string | null | undefined;
  onOpenSession: (id: string) => void;
  /** The runs of the bot's schedules. */
  runs: ScreenState<RunsBoard>;
  onRetryRuns: () => void;
  onAllRuns: () => void;
  onTab: (tab: BotTab) => void;
  onMore: (listing: Listing) => void;
  onOpenMemory: (file: string) => void;
  onOpenFolder: (path: string) => void;
  onSettings: (tab?: SettingsTab) => void;
  /** The chat of the agent, narrowed to its sessions. */
  sessions?: ReactNode;
  settings: Pick<BotSettingsProps, "onTab" | "onGeneral" | "onDraft" | "onSave" | "onClose" | "onReload" | "onOverwrite">;
  /** The agent's chat with a prompt in the composer (the Skills tab's Install box). */
  onAskNow?: ((prompt: string) => void) | undefined;
  /** What New session or Use was refused, word for word. */
  refusal?: { what: "session" | "harness"; message: string } | null | undefined;
  /** The PC's page (UX11-35): what it reads beside `bots show`, and what it does. */
  agent?: AgentPcProps | undefined;
}

export function BotDetailView(props: BotDetailViewProps) {
  const { state, ui, onBack } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const leave = onBack ?? (pc ? props.onBots : undefined);
  const back = leave ? { label: "Agents", onPress: leave } : undefined;
  const view = state.data;
  if (state.status === "loading") {
    return (
      <Screen title="Agent" large back={back} own>
        <Skeleton label="Loading the agent" slow={state.slow} shape="detail" />
      </Screen>
    );
  }
  if (view === null) {
    // `bots show` answers BOT_NOT_FOUND for an id that is not an agent: nothing to try again, so say so, like a run that is gone.
    if (state.error?.code === "BOT_NOT_FOUND" && props.onBots) {
      return (
        <Screen title="Agent" large back={back} own>
          <EmptyState icon="search" title="This agent does not exist" action={{ label: "Open Agents", onPress: props.onBots, variant: "secondary" }}>
            <Stack gap={2}>
              <Text>{state.error.message}</Text>
              <Text tone="muted">It was deleted, or it never existed on this computer. Open Agents to pick another one.</Text>
            </Stack>
          </EmptyState>
        </Screen>
      );
    }
    return (
      <Screen title="Agent" large back={back} own>
        <Notice tone="danger" title="The agent did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const { bot } = view;
  const status = botStatus(bot);
  const overview = {
    bot: view,
    ui,
    onOpenSession: props.onOpenSession,
    onMore: () => props.onMore("sessions"),
    runs: props.runs,
    onRetry: props.onRetryRuns,
    onAllRuns: props.onAllRuns,
  };
  if (pc && props.agent) {
    const advanced = advancedTabOf(ui.tab);
    if (advanced !== null) {
      return <AdvancedPage {...props} view={view} tab={advanced} back={back} />;
    }
    const problems = [props.enableFailed, props.refusal?.message].filter((text): text is string => typeof text === "string" && text !== "");
    return (
      <AgentPageView
        {...props.agent}
        view={view}
        state={state}
        tab={MAIN_TABS.find((tab) => tab === ui.tab) ?? "home"}
        onTab={props.onTab}
        onBack={() => leave?.()}
        onRetry={props.onRetry}
        sessions={props.sessions}
        skills={<SkillsSection agent={bot.id} name={bot.name} now={props.now} onAskNow={(prompt) => props.onAskNow?.(prompt)} />}
        problems={problems}
        changes={props.changes ?? []}
        runs={
          <div data-testid="bot-runs">
            <BotRuns api={props.schedules} now={props.now} bot={bot.id} onOpenSession={props.onOpenSession} onAllRuns={props.onAllRuns} />
          </div>
        }
      />
    );
  }
  // The phone and the tablet: the agent read-only, as cards, with Chat.
  return (
    <Screen title={bot.name} large status={{ tone: bot.enabled ? "success" : "muted", label: status.label }} subtitle={placeOf(bot)} back={back}>
      <WideButton icon="message" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled} onPress={props.onChat} />
      {state.stale && state.error ? (
        <Notice tone="warning" title="The agent could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <NewChats changes={props.changes ?? []} />
      {bot.enabled ? null : (
        <Notice tone="warning" title={`${bot.name} is off`}>
          <Stack gap={2}>
            <Text>An agent that is off cannot be chatted with, and its schedules do not fire. Turn it on from a terminal on the PC.</Text>
            <Code label="Command">{`vth bots enable ${bot.id}`}</Code>
          </Stack>
        </Notice>
      )}
      {state.status === "empty" ? (
        <Notice tone="info" title="This agent is new">
          It has no chats, skills of its own or files yet. Start a chat with it to begin.
        </Notice>
      ) : null}
      <AppBot {...overview} onMoreMemory={() => props.onMore("memory")} />
    </Screen>
  );
}

/** The Advanced page of an agent on the PC: what it is and holds, in tabs, with the settings popup. Skills are the agent
 * page's own tab, so its tab here goes there. */
function AdvancedPage(props: BotDetailViewProps & { view: BotView; tab: AdvancedTab; back: { label: string; onPress: () => void } | undefined }) {
  const { state, profile, ui, view, tab } = props;
  const { bot } = view;
  const status = botStatus(bot);
  const skills = profile.data?.skills.length;
  const tabs: TabOption[] = [
    { id: "overview", label: "Overview" },
    { id: "profile", label: "Profile" },
    { id: "skills", label: "Skills", ...(skills === undefined ? {} : { count: skills }) },
    { id: "memory", label: "Memory", count: view.memory.length },
    { id: "files", label: "Files", count: view.stats.files },
  ];
  const body = (() => {
    switch (tab) {
      case "overview":
        return <Overview bot={view} ui={ui} schedules={props.schedules} now={props.now} onOpenSession={props.onOpenSession} onMore={() => props.onMore("sessions")} onAllRuns={props.onAllRuns} />;
      case "profile":
        return <ProfileTab profile={profile} onRetry={props.onRetryProfile} onEdit={(file: ProfileFileName) => props.onSettings(file)} />;
      case "memory":
        return <MemoryTab bot={view} ui={ui} text={props.memory} open={ui.memoryFile ?? view.memory[0]?.name ?? null} onOpen={props.onOpenMemory} onMore={() => props.onMore("memory")} onRetry={props.onRetryMemory} />;
      case "files":
        return <FilesTab state={props.files} ui={ui} folder={ui.folder} onOpenFolder={props.onOpenFolder} onMore={() => props.onMore("files")} onRetry={props.onRetryFiles} />;
    }
  })();
  const aside = (
    <>
      <Badge label={status.label} tone={status.tone} />
      <Button icon="message" variant="primary" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled} onPress={props.onChat} />
      <Button icon="settings" variant="secondary" label="Settings" popup="dialog" disabled={profile.data === null} onPress={() => props.onSettings()} />
    </>
  );
  return (
    <>
      <Screen title={bot.name} subtitle={placeOf(bot)} back={{ label: bot.name, onPress: () => props.onTab("settings") }} aside={aside} own>
        <Stack gap={4}>
          {state.stale && state.error ? (
            <Notice tone="warning" title="The agent could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
              {state.error.message}
            </Notice>
          ) : null}
          <NewChats changes={props.changes ?? []} />
          {props.enableFailed ? (
            <Notice tone="danger" title="That did not work">
              {props.enableFailed}
            </Notice>
          ) : null}
          {bot.enabled ? null : (
            <Notice tone="warning" title={`${bot.name} is off`} action={{ label: "Turn on", onPress: () => void props.onEnable(true), variant: "secondary" }}>
              An agent that is off cannot be chatted with, and its schedules do not fire.
            </Notice>
          )}
          {state.status === "empty" ? (
            <Notice tone="info" title="This agent is new">
              It has no chats, skills of its own or files yet. Start a chat with it to begin.
            </Notice>
          ) : null}
          <Tabs label="Agent" tabs={tabs} active={tab} onSelect={(id) => props.onTab(id as BotTab)}>
            {body}
          </Tabs>
        </Stack>
      </Screen>
      {ui.settings && profile.data ? <BotSettings settings={ui.settings} bot={view} profile={profile.data} ui={ui} onMoreSkills={() => props.onMore("skills")} {...props.settings} /> : null}
    </>
  );
}

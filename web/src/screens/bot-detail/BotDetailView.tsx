import type { BotFilesView, BotProfile, BotView, MemoryText, ProfileFileName } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import type { RunsBoard, SchedulesApi } from "../../design/contract/schedules";
import type { ReactNode } from "react";
import { Badge, Button, Card, Code, EmptyState, HarnessBadge, Notice, Screen, Skeleton, Stack, Tabs, Text, useDevice, WideButton, type TabOption } from "../../design/primitives";
import type { HarnessRow } from "../chat/providers";
import { AdvancedNav, HarnessCard, SchedulesTab, SessionsTab } from "./AgentTabs";
import { SkillsSection } from "./SkillsSection";
import { botStatus } from "../bots/format";
import { BotSettings, type BotSettingsProps } from "./BotSettings";
import { FilesTab } from "./FilesTab";
import { MemoryTab } from "./MemoryTab";
import { AppBot } from "./AppBot";
import { Overview } from "./Overview";
import { ProfileTab } from "./ProfileTab";
import { mainTabOf, type BotDetailUi, type BotTab, type Listing, type SettingsTab } from "./botDetail";
import { subtitleOf } from "./format";

// S-22: an agent's page (Spec 16 section 18.22, UX-08j design agent-page). On the PC: Home, Sessions, Schedules, Skills
// and Settings in tabs, Settings with its Advanced parts (Profile, Memory, Files), and the settings popup that edits the
// profile (Spec 39 section 8). In the app: the agent read-only, as cards, with Chat.

/** A chat that was added to this bot while the page was open. */
export interface BotChange {
  name: string;
  title: string;
  at: string;
}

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
  settings: Pick<BotSettingsProps, "onTab" | "onGeneral" | "onDraft" | "onSave" | "onClose" | "onReload" | "onOverwrite">;
  /** The host's settings dialog while it is open (it replaces the popup of this screen). */
  hosted?: ReactNode;
  /** The rows of `chat harnesses list`: the providers of New session and of the Harness card. */
  rows?: readonly HarnessRow[] | undefined;
  onNewSession?: ((harness: string) => unknown) | undefined;
  onUseHarness?: ((harness: string) => unknown) | undefined;
  onAllSchedules?: (() => void) | undefined;
  /** The agent's chat with a prompt in the composer (the Skills tab's Install box). */
  onAskNow?: ((prompt: string) => void) | undefined;
  /** What New session or Use was refused, word for word. */
  refusal?: { what: "session" | "harness"; message: string } | null | undefined;
}

export function BotDetailView(props: BotDetailViewProps) {
  const { state, profile, ui, onBack } = props;
  const { platform } = useDevice();
  const pc = platform === "pc";
  const back = onBack ? { label: "Bots", onPress: onBack } : undefined;
  const view = state.data;
  if (state.status === "loading") {
    return (
      <Screen title="Bot" large back={back}>
        <Skeleton label="Loading the bot" slow={state.slow} shape="detail" />
      </Screen>
    );
  }
  if (view === null) {
    // `bots show` answers BOT_NOT_FOUND for an id that is not a bot: nothing to try again, so say so, like a run that is gone.
    if (state.error?.code === "BOT_NOT_FOUND" && props.onBots) {
      return (
        <Screen title="Bot" large back={back}>
          <EmptyState icon="search" title="This bot does not exist" action={{ label: "Open Bots", onPress: props.onBots, variant: "secondary" }}>
            <Stack gap={2}>
              <Text>{state.error.message}</Text>
              <Text tone="muted">It was deleted, or it never existed on this computer. Open Bots to pick another one.</Text>
            </Stack>
          </EmptyState>
        </Screen>
      );
    }
    return (
      <Screen title="Bot" large back={back}>
        <Notice tone="danger" title="The bot did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The PC did not answer."}
        </Notice>
      </Screen>
    );
  }
  const { bot } = view;
  const status = botStatus(bot);
  const aside = pc ? (
    <>
      {bot.harness.name ? <HarnessBadge harness={bot.harness.name} size={24} label={`Answers with ${bot.harness.name}`} /> : null}
      <Badge label={status.label} tone={status.tone} />
      <Button icon="message" variant="primary" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled} onPress={props.onChat} />
      <Button icon="settings" variant="secondary" label="Settings" popup="dialog" disabled={profile.data === null} onPress={() => props.onSettings()} />
      {bot.kind === "father" ? null : (
        <Button variant="secondary" label={bot.enabled ? "Disable" : "Enable"} context={bot.name} onPress={() => props.onEnable(!bot.enabled)} />
      )}
    </>
  ) : undefined;
  const overview = {
    bot: view,
    ui,
    onOpenSession: props.onOpenSession,
    onMore: () => props.onMore("sessions"),
    runs: props.runs,
    onRetry: props.onRetryRuns,
    onAllRuns: props.onAllRuns,
  };
  const rows = props.rows ?? [];
  const tabs: TabOption[] = [
    { id: "home", label: "Home" },
    { id: "sessions", label: "Sessions", count: view.sessions.length },
    { id: "schedules", label: "Schedules" },
    { id: "skills", label: "Skills" },
    { id: "settings", label: "Settings" },
  ];
  const openMemory = ui.memoryFile ?? view.memory[0]?.name ?? null;
  const advanced = (part: ReactNode) => (
    <Stack gap={3}>
      <AdvancedNav tab={ui.tab} onTab={props.onTab} />
      {part}
    </Stack>
  );
  const body = (() => {
    switch (ui.tab) {
      case "home":
        return <Overview {...overview} schedules={props.schedules} now={props.now} />;
      case "sessions":
        return <SessionsTab {...overview} rows={rows} onNewSession={(harness) => props.onNewSession?.(harness)} refusal={props.refusal?.what === "session" ? props.refusal.message : null} />;
      case "schedules":
        return <SchedulesTab bot={view} schedules={props.schedules} now={props.now} onOpenSession={props.onOpenSession} onAllRuns={props.onAllRuns} onAllSchedules={() => props.onAllSchedules?.()} />;
      case "skills":
        return <SkillsSection agent={bot.id} name={bot.name} now={props.now} onAskNow={(prompt) => props.onAskNow?.(prompt)} />;
      case "settings":
        return advanced(
          <>
            <HarnessCard bot={bot} rows={rows} onUse={(harness) => props.onUseHarness?.(harness)} disabled={bot.kind === "father"} refusal={props.refusal?.what === "harness" ? props.refusal.message : null} />
            <Card title="Name, description and model" headingLevel={2}>
              <Stack gap={2} align="start">
                <Text tone="muted">The name, the description, the model and the effort are edited in the settings dialog, with the profile files and the skills.</Text>
                <Button variant="secondary" icon="settings" label="Edit settings" popup="dialog" disabled={profile.data === null} onPress={() => props.onSettings()} />
              </Stack>
            </Card>
          </>,
        );
      case "profile":
        return advanced(<ProfileTab profile={profile} onRetry={props.onRetryProfile} onEdit={(file: ProfileFileName) => props.onSettings(file)} />);
      case "memory":
        return advanced(<MemoryTab bot={view} ui={ui} text={props.memory} open={openMemory} onOpen={props.onOpenMemory} onMore={() => props.onMore("memory")} onRetry={props.onRetryMemory} />);
      case "files":
        return advanced(<FilesTab state={props.files} ui={ui} folder={ui.folder} onOpenFolder={props.onOpenFolder} onMore={() => props.onMore("files")} onRetry={props.onRetryFiles} />);
    }
  })();
  return (
    <>
      <Screen title={bot.name} large status={{ tone: bot.enabled ? "success" : "muted", label: status.label }} subtitle={subtitleOf(bot)} back={back} aside={aside}>
        {pc ? null : <WideButton icon="message" label="Chat" context={`with ${bot.name}`} disabled={!bot.enabled} onPress={props.onChat} />}
        {state.stale && state.error ? (
          <Notice tone="warning" title="The bot could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error.message}
          </Notice>
        ) : null}
        {(props.changes ?? []).slice(-2).map((change) => (
          <Notice key={change.at} tone="info" title={`${change.name} has a new chat`}>
            {`${change.title}. Its chats are updated below.`}
          </Notice>
        ))}
        {props.enableFailed ? (
          <Notice tone="danger" title={`${bot.name} was not changed`}>
            {props.enableFailed}
          </Notice>
        ) : null}
        {bot.enabled ? null : (
          <Notice tone="warning" title={`${bot.name} is off`}>
            <Stack gap={2}>
              <Text>{pc ? "A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on with Enable." : "A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on from a terminal on the PC."}</Text>
              {pc ? null : <Code label="Command">{`vth bots enable ${bot.id}`}</Code>}
            </Stack>
          </Notice>
        )}
        {state.status === "empty" ? (
          <Notice tone="info" title="This bot is new">
            It has no chats, skills of its own or files yet. Start a chat with it to begin.
          </Notice>
        ) : null}
        {pc ? (
          <Tabs label="Agent" tabs={tabs} active={mainTabOf(ui.tab)} onSelect={(id) => props.onTab(id as BotTab)}>
            {body}
          </Tabs>
        ) : (
          <AppBot {...overview} onMoreMemory={() => props.onMore("memory")} />
        )}
      </Screen>
      {pc ? props.hosted : null}
      {pc && ui.settings && profile.data ? (
        <BotSettings
          settings={ui.settings}
          bot={view}
          profile={profile.data}
          ui={ui}
          onMoreSkills={() => props.onMore("skills")}
          {...props.settings}
        />
      ) : null}
    </>
  );
}

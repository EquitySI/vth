import type { BotView } from "../../design/contract/bots";
import { PROVIDER_STATE_WORD, sameHarness, type ProviderInfo } from "../../design/contract/providers";
import { AvatarField } from "../../components/bots/AvatarField";
import { Button, Grid, HarnessBadge, Notice, ProviderSelect, Select, SettingList, SettingRow, SettingSection, Stack, StatusChip, Text, TextArea, TextField, type AvatarValue } from "../../design/primitives";
import { PluginNeeded } from "../chat/PluginNeeded";
import type { MissingHarness } from "../chat/providers";
import { draftOf, draftProblem, isDirty, type Draft } from "./agentPage";

// The Settings tab of an agent (UX11-35, design agent-page): an inline form (the name, what it does, the harness, the
// model and the effort) with Save changes and Revert, On or off, the ways to the Advanced page (the profile files, the
// memory and the files) and Delete. Save sends only what changed (`bots edit`).

export interface AgentSettingsTabProps {
  bot: BotView["bot"];
  avatar: AvatarValue;
  /** `bots avatar`: a choice is written at once. */
  onAvatar: (value: AvatarValue) => Promise<unknown>;
  draft: Draft | null;
  /** The names of the other agents: the form refuses one of them. */
  taken: readonly string[];
  /** The harnesses with their state on this PC. */
  providers: readonly ProviderInfo[];
  /** What a harness that nothing on this PC serves needs, or null. */
  missingOf?: ((harness: string | null) => MissingHarness | null) | undefined;
  /** Go to an address of this app (the review of that plugin). */
  onNavigate?: ((address: string) => void) | undefined;
  saving: boolean;
  saved: boolean;
  /** What `bots edit` refused, word for word. */
  refusal: string | null;
  onDraft: (change: Partial<Draft>) => void;
  onSave: () => void;
  onRevert: () => void;
  onTurn: (on: boolean) => void;
  onAskDelete: () => void;
  /** The Advanced page: the profile files, the memory or the files. */
  onAdvanced: (tab: "profile" | "memory" | "files") => void;
}

export function AgentSettingsTab(props: AgentSettingsTabProps) {
  const { bot, providers } = props;
  const draft = props.draft ?? draftOf(bot);
  const dirty = isDirty(bot, props.draft);
  const problem = draftProblem(draft, props.taken);
  const chief = bot.kind === "father";
  const provider = providers.find((entry) => sameHarness(entry.id, draft.harness)) ?? null;
  const models = provider?.models ?? [];
  const efforts = provider?.efforts ?? [];
  const missing = props.missingOf?.(draft.harness) ?? null;
  const unready = provider !== null && provider.state !== "ready" && missing === null;
  return (
    <Stack gap={5}>
      <SettingSection id="who" title="Who it is">
        <Stack gap={4}>
          <Stack direction="row" gap={4} align="start">
            <AvatarField name={bot.name} value={props.avatar} size={56} onSave={props.onAvatar} />
            <Stack gap={1} grow>
              <TextField label="Name" value={draft.name} onChange={(name) => props.onDraft({ name })} {...(problem ? { error: problem } : {})} />
            </Stack>
          </Stack>
          <TextArea label="What it does" rows={2} value={draft.description} placeholder="Who it is and what it does" onChange={(description) => props.onDraft({ description })} />
        </Stack>
      </SettingSection>
      <SettingSection id="answers" title="How it answers" note="The default for new sessions. A chat can switch for itself.">
        <Stack gap={3}>
          {/* The page says it of the harness the agent has; here it is said of another one that was picked. */}
          {missing && props.onNavigate && draft.harness !== bot.harness.name ? <PluginNeeded needs="This agent" missing={missing} onNavigate={props.onNavigate} /> : null}
          {unready && provider ? (
            <Notice tone="warning" title={`${provider.name} ${provider.state === "not-installed" ? "is not installed" : "needs a sign-in"}`}>
              <Stack gap={1}>
                {provider.hint ? <Text>{provider.hint}</Text> : null}
                <Text>{`Until then ${bot.name} cannot answer with it: pick another harness.`}</Text>
              </Stack>
            </Notice>
          ) : null}
          <Grid min={240} gap={4}>
            {/* `bots edit` cannot clear a harness: the chat default is offered only to an agent that has none. */}
            <ProviderSelect
              label="Harness"
              value={draft.harness}
              providers={providers}
              defaultLabel={bot.harness.name === null ? "Chat default" : undefined}
              onChange={(id) => props.onDraft({ harness: id, model: null, effort: null })}
            />
            {draft.harness && models.length > 0 ? (
              <Select
                label="Model"
                value={draft.model ?? ""}
                options={[{ value: "", label: "Harness default" }, ...models.map((model) => ({ value: model.id, label: model.name }))]}
                onChange={(model) => props.onDraft({ model: model === "" ? null : model })}
              />
            ) : null}
            {draft.harness && efforts.length > 0 ? (
              <Select
                label="Effort"
                value={draft.effort ?? ""}
                options={[{ value: "", label: "Harness default" }, ...efforts.map((effort) => ({ value: effort, label: effort }))]}
                onChange={(effort) => props.onDraft({ effort: effort === "" ? null : effort })}
              />
            ) : null}
          </Grid>
          {provider ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <HarnessBadge harness={provider.id} size={20} />
              <Text weight="medium">{provider.name}</Text>
              <StatusChip label={PROVIDER_STATE_WORD[provider.state]} tone={provider.state === "ready" ? "success" : "warning"} icon={provider.state === "ready" ? "check" : provider.state === "needs-login" ? "lock" : "alert"} />
            </Stack>
          ) : null}
        </Stack>
      </SettingSection>
      {props.refusal ? (
        <Notice tone="danger" title="That did not work">
          {props.refusal}
        </Notice>
      ) : null}
      <Stack direction="row" gap={2} align="center" wrap>
        <Button label="Save changes" busy={props.saving} disabled={!dirty || problem !== null} onPress={props.onSave} />
        <Button label="Revert" variant="ghost" disabled={!dirty || props.saving} onPress={props.onRevert} />
        {props.saved ? <Text tone="success" announce>Saved.</Text> : null}
      </Stack>
      {chief ? null : (
        <SettingSection id="state" title="On or off" note="An agent that is off cannot be chatted with and its schedules do not fire.">
          <SettingList>
            <SettingRow label={bot.enabled ? "On" : "Off"} hint={bot.enabled ? "It answers in chat and its schedules fire." : "Turn it on to chat with it again."}>
              <Button label={bot.enabled ? "Turn off" : "Turn on"} context={bot.name} variant="secondary" icon={bot.enabled ? "stop" : "play"} onPress={() => props.onTurn(!bot.enabled)} />
            </SettingRow>
          </SettingList>
        </SettingSection>
      )}
      <SettingSection id="advanced" title="Advanced" note="The profile files, the memory and the files of this agent.">
        <SettingList>
          <SettingRow label="Profile" hint="AGENTS.md, SOUL.md and MEMORY.md.">
            <Button label="Open" context="Profile" variant="secondary" onPress={() => props.onAdvanced("profile")} />
          </SettingRow>
          <SettingRow label="Memory" hint="What it remembers between sessions.">
            <Button label="Open" context="Memory" variant="secondary" onPress={() => props.onAdvanced("memory")} />
          </SettingRow>
          <SettingRow label="Files" hint="Its own folder of files.">
            <Button label="Open" context="Files" variant="secondary" onPress={() => props.onAdvanced("files")} />
          </SettingRow>
        </SettingList>
      </SettingSection>
      {chief ? null : (
        <SettingSection id="delete" title="Delete">
          <SettingList>
            <SettingRow label="Delete this agent" hint="Its memory and files move to the trash of this computer. Its chats are kept.">
              <Button label="Delete agent" variant="danger" icon="trash" onPress={props.onAskDelete} />
            </SettingRow>
          </SettingList>
        </SettingSection>
      )}
    </Stack>
  );
}

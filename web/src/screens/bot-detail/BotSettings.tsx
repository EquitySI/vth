import type { BotProfile, BotView, HarnessOption, ProfileFileName } from "../../design/contract/bots";
import { Button, Dialog, KeyValue, Notice, Select, Stack, Tabs, Text, TextArea, TextField, type TabOption } from "../../design/primitives";
import { SkillList } from "./SkillsTab";
import {
  FILES,
  canSave,
  fileChanged,
  generalChanged,
  settingsProblems,
  textOf,
  type BotDetailUi,
  type GeneralForm,
  type SettingsTab,
  type SettingsUi,
} from "./botDetail";
import { FILE_LIMITS, bytesText, limitText, utf8Length } from "./format";

// The settings popup of a bot (PC only, Spec 39 section 8.1): General, the three profile files and the skills. Chats
// are renamed and deleted in Chat. Save sends only what changed, each file with the digest it was loaded with. A file that changed on disk
// since it was opened shows a banner with Reload and Overwrite; nothing is overwritten without a click on it.

export interface BotSettingsProps {
  settings: SettingsUi;
  bot: BotView;
  profile: BotProfile;
  ui: BotDetailUi;
  onTab: (tab: SettingsTab) => void;
  onGeneral: (change: Partial<GeneralForm>) => void;
  onDraft: (file: ProfileFileName, text: string) => void;
  onSave: () => unknown;
  onClose: () => void;
  onReload: (file: ProfileFileName) => unknown;
  onOverwrite: (file: ProfileFileName) => unknown;
  onMoreSkills: () => void;
}

const REASONING = ["low", "medium", "high"];

const ABOUT: Record<ProfileFileName, string> = {
  "AGENTS.md": "The instructions of the agent: what it is for and the rules it follows. The platform adds its own text below.",
  "SOUL.md": "The manner of the agent. Short and plain works best.",
  "MEMORY.md": "The index of the agent's memory: one line for each thing it keeps, as - YYYY-MM-DD: text.",
};

/** The harnesses of this PC, and the one the agent has when the list does not hold it (an older vth, or no list yet). */
function harnessOptions(listed: BotSettingsProps["settings"]["harnesses"], own: string): (HarnessOption & { display_name?: string | undefined })[] {
  const rows = listed ?? [];
  return own === "" || rows.some((row) => row.name === own) ? rows : [...rows, { name: own, ready: true }];
}

function General({ settings, bot, profile, onGeneral }: Pick<BotSettingsProps, "settings" | "bot" | "profile" | "onGeneral">) {
  const { general, father } = settings;
  const nameProblem = !father && general.name.trim() === "" ? "Give the agent a name." : undefined;
  return (
    <Stack gap={4}>
      {father ? (
        <Notice tone="info" title="The chief of staff's fields are fixed">
          Its name, description and harness cannot change. Its three files and its skills can.
        </Notice>
      ) : null}
      <TextField label="Name" value={general.name} onChange={(name) => onGeneral({ name })} readOnly={father} error={nameProblem} />
      <TextArea label="Description" value={general.description} onChange={(description) => onGeneral({ description })} rows={3} readOnly={father} hint="What the agent is for, in a line." />
      <Select
        label="Harness"
        value={general.harness}
        onChange={(harness) => onGeneral({ harness })}
        disabled={father}
        options={[
          { value: "", label: "Chat default" },
          ...harnessOptions(settings.harnesses, general.harness).map((harness) => ({
            value: harness.name,
            label: harness.display_name || harness.name,
            disabled: !harness.ready,
            detail: harness.ready ? undefined : "not ready",
          })),
        ]}
      />
      <Stack direction="row" gap={3} align="start" wrap>
        <TextField label="Model" value={general.model} onChange={(model) => onGeneral({ model })} mono readOnly={father} placeholder="default" hint="Empty keeps the harness's own." />
        <Select
          label="Reasoning"
          value={general.reasoning}
          onChange={(reasoning) => onGeneral({ reasoning })}
          disabled={father}
          options={[{ value: "", label: "Default" }, ...REASONING.map((level) => ({ value: level, label: level }))]}
        />
      </Stack>
      <KeyValue
        columns={1}
        items={[
          { label: "Id", value: bot.bot.id, mono: true },
          { label: "Template", value: profile.template ?? "None (it cannot be changed)" },
        ]}
      />
    </Stack>
  );
}

function FileEditor({ file, settings, onDraft, onReload, onOverwrite }: { file: ProfileFileName } & Pick<BotSettingsProps, "settings" | "onDraft" | "onReload" | "onOverwrite">) {
  const text = textOf(settings, file);
  const bytes = utf8Length(text);
  const limit = FILE_LIMITS[file];
  const conflict = settings.conflicts.includes(file);
  return (
    <Stack gap={3}>
      {conflict ? (
        <Notice
          tone="warning"
          title={`${file} changed on disk since you opened it`}
          action={{ label: "Reload", onPress: () => onReload(file) }}
          secondaryAction={{ label: "Overwrite", onPress: () => onOverwrite(file) }}
        >
          Reload loads the file again and drops what you typed. Overwrite writes what you typed over it.
        </Notice>
      ) : null}
      <TextArea
        label={file}
        value={text}
        onChange={(value) => onDraft(file, value)}
        rows={12}
        mono
        hint={ABOUT[file]}
        counter={`${limitText(bytes, limit)}${fileChanged(settings, file) ? " · changed" : ""}`}
        error={bytes > limit ? `${file} is over its limit by ${bytesText(bytes - limit)}.` : undefined}
      />
    </Stack>
  );
}

export function BotSettings(props: BotSettingsProps) {
  const { settings, bot, profile, ui } = props;
  const problems = settingsProblems(settings);
  const tabs: TabOption[] = [
    { id: "general", label: "General" },
    { id: "AGENTS.md", label: "AGENTS.md" },
    { id: "SOUL.md", label: "SOUL.md" },
    { id: "MEMORY.md", label: "MEMORY.md" },
    { id: "skills", label: "Skills" },
  ];
  const changed = generalChanged(settings) || FILES.some((file) => fileChanged(settings, file));
  const body = (() => {
    switch (settings.tab) {
      case "general":
        return <General settings={settings} bot={bot} profile={profile} onGeneral={props.onGeneral} />;
      case "skills":
        return (
          <Stack gap={3}>
            <Text tone="muted">Own skills are written by the agent, or with vth bots skills set. Shared and built-in skills are read-only here.</Text>
            <SkillList skills={profile.skills} limit={ui.limits.skills} onMore={props.onMoreSkills} />
          </Stack>
        );
      default:
        return <FileEditor file={settings.tab} settings={settings} onDraft={props.onDraft} onReload={props.onReload} onOverwrite={props.onOverwrite} />;
    }
  })();
  return (
    <Dialog
      title={`Settings of ${bot.bot.name}`}
      icon="settings"
      onClose={props.onClose}
      actions={
        <>
          <Button variant="ghost" label={changed ? "Cancel" : "Close"} onPress={props.onClose} />
          <Button label="Save" busy={settings.sending} disabled={!canSave(settings)} onPress={props.onSave} />
        </>
      }
    >
      <Stack gap={4}>
        {settings.refusal ? (
          <Notice tone="danger" title="Nothing was saved">
            {settings.refusal}
          </Notice>
        ) : null}
        {settings.saved.length > 0 ? (
          <Notice tone="success" title={`Saved: ${settings.saved.join(", ")}`}>
            {settings.conflicts.length > 0 ? `${settings.conflicts.join(", ")} was not written: it changed on disk. Pick Reload or Overwrite on its tab.` : "The agent uses them from its next turn."}
          </Notice>
        ) : null}
        {problems.length > 0 ? (
          <Notice tone="warning" title="Save is off">
            {problems[0]?.message}
          </Notice>
        ) : null}
        <Tabs label="Settings" tabs={tabs} active={settings.tab} onSelect={(id) => props.onTab(id as SettingsTab)}>
          {body}
        </Tabs>
      </Stack>
    </Dialog>
  );
}

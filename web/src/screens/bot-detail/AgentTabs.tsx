import { Segmented } from "../../design/primitives";
import { ADVANCED_TABS, type BotTab } from "./botDetail";

// Settings' row of an agent's page (UX-08j): General (the inline form), then the profile, the memory and the files, each
// its own address.

const ADVANCED_WORD: Record<(typeof ADVANCED_TABS)[number], string> = { profile: "Profile", memory: "Memory", files: "Files" };

export function AdvancedNav({ tab, onTab }: { tab: BotTab; onTab: (tab: BotTab) => void }) {
  return (
    <Segmented
      label="Settings part"
      size="sm"
      value={tab}
      onChange={(value) => onTab(value as BotTab)}
      options={[{ value: "settings", label: "General" }, ...ADVANCED_TABS.map((value) => ({ value, label: ADVANCED_WORD[value] }))]}
    />
  );
}

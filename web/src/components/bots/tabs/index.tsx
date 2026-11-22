import React from "react";
import type { BotInfo } from "../../../api/bots-types";
import { ActivityTab } from "./ActivityTab";
import { ChatTab } from "./ChatTab";
import { FilesTab } from "./FilesTab";
import { InstructionsTab } from "./InstructionsTab";
import { MemoryTab } from "./MemoryTab";
import { SchedulesTab } from "./SchedulesTab";
import { SettingsTab } from "./SettingsTab";
import { SkillsTab } from "./SkillsTab";

export interface BotTabProps {
  bot: BotInfo;
}

export const BOT_TABS: Record<string, React.ComponentType<BotTabProps>> = {
  chat: ChatTab,
  instructions: InstructionsTab,
  skills: SkillsTab,
  memory: MemoryTab,
  files: FilesTab,
  schedules: SchedulesTab,
  settings: SettingsTab,
  activity: ActivityTab,
};

export {
  ActivityTab,
  ChatTab,
  FilesTab,
  InstructionsTab,
  MemoryTab,
  SchedulesTab,
  SettingsTab,
  SkillsTab,
};

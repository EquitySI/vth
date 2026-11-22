import type { BotInfo, Department } from "../../api/types";

export interface BotSection {
  type: "father" | "department" | "unassigned";
  title: string;
  subtitle?: string;
  departmentId?: string;
  data: BotInfo[];
}

export interface OrgResult {
  sections: BotSection[];
  fatherBot: BotInfo | null;
  otherBotsCount: number;
}

/**
 * Builds sections for SectionList following Spec 31 Section 9.2:
 * 1. Section "Chief of staff" with the chief of staff bot (if present)
 * 2. One section per department in array order:
 *    - title = department.name
 *    - subtitle = department.description
 *    - members: head first with is_head=true, then other members in order
 * 3. Section "No department" for unassigned bots (if any)
 */
export function buildOrgSections(
  bots: BotInfo[],
  departments: Department[],
  unassigned: string[] = []
): OrgResult {
  const botMap = new Map<string, BotInfo>();
  let fatherBot: BotInfo | null = null;
  let otherBotsCount = 0;

  for (const bot of bots) {
    if (bot.kind === "father" || bot.id === "father") {
      fatherBot = bot;
    } else {
      botMap.set(bot.id, bot);
      otherBotsCount++;
    }
  }

  const sections: BotSection[] = [];

  // 1. Chief of staff section
  if (fatherBot) {
    sections.push({
      type: "father",
      title: "Chief of staff",
      data: [fatherBot],
    });
  }

  // 2. Department sections
  const assignedBotIds = new Set<string>();

  for (const dept of departments) {
    const deptBots: BotInfo[] = [];

    // Head first
    if (dept.head && botMap.has(dept.head)) {
      const headBot = botMap.get(dept.head)!;
      deptBots.push({
        ...headBot,
        is_head: true,
        department: dept.id,
      });
      assignedBotIds.add(dept.head);
    }

    // Other members in order
    for (const memberId of dept.members) {
      if (memberId !== dept.head && botMap.has(memberId)) {
        const memberBot = botMap.get(memberId)!;
        deptBots.push({
          ...memberBot,
          is_head: false,
          department: dept.id,
        });
        assignedBotIds.add(memberId);
      }
    }

    sections.push({
      type: "department",
      title: dept.name,
      subtitle: dept.description,
      departmentId: dept.id,
      data: deptBots,
    });
  }

  // 3. Unassigned ("No department") section
  const unassignedBots: BotInfo[] = [];
  const processedUnassignedIds = new Set<string>();

  // Process explicit unassigned list from departments response
  for (const botId of unassigned) {
    if (botMap.has(botId) && !processedUnassignedIds.has(botId)) {
      unassignedBots.push(botMap.get(botId)!);
      processedUnassignedIds.add(botId);
    }
  }

  // Also include any non-father bot that is not assigned to a department
  for (const [botId, bot] of botMap.entries()) {
    if (!assignedBotIds.has(botId) && !processedUnassignedIds.has(botId)) {
      unassignedBots.push(bot);
      processedUnassignedIds.add(botId);
    }
  }

  if (unassignedBots.length > 0) {
    sections.push({
      type: "unassigned",
      title: "No department",
      data: unassignedBots,
    });
  }

  return {
    sections,
    fatherBot,
    otherBotsCount,
  };
}

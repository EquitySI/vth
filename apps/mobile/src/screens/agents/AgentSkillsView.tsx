import type { BotSkillInfo, BotSkillText } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { own } from "../../design/i18n";
import { Badge, BottomSheet, GroupCard, GroupList, Notice, PaneHint, Parts, RichText, RowSwitch, Skeleton, Stack, Text } from "../../design/primitives";
import { formatAgo, plural } from "../shared/format";
import { useNow } from "../shared/clock";
import type { Flips } from "../shared/flips";
import { bodyOf } from "./memory";

// The skills of an agent, opened from its settings: every skill it can use with where it comes from and a switch for this
// agent. A row opens the text of the skill. One that another of the same name stands in for, or that cannot be used, says so.

const SOURCE_WORD: Record<BotSkillInfo["source"], string> = { own: "Own", shared: "Shared", builtin: "Built in" };
const OVERRIDDEN_WORD: Record<BotSkillInfo["source"], string> = { own: "Replaced by its own", shared: "Replaced by the shared one", builtin: "Replaced by the built in one" };
const RANK: Record<BotSkillInfo["source"], number> = { own: 0, shared: 1, builtin: 2 };

/** A skill of the list: two of one name differ by where they come from. */
export const skillKey = (skill: Pick<BotSkillInfo, "source" | "name">): string => `${skill.source} ${skill.name}`;

/** Its own first, then the shared ones, then those built in; by name inside. */
/** How many skills the agent can use, and how many of them are on: one that another of the same name stands in for is none. */
export function skillsOn(skills: readonly BotSkillInfo[], flips: Readonly<Record<string, boolean>>): { on: number; of: number } {
  const used = skills.filter((skill) => skill.overridden === null);
  return { on: used.filter((skill) => flips[skillKey(skill)] ?? skill.enabled).length, of: used.length };
}

function foundSkills(skills: readonly BotSkillInfo[], query: string): BotSkillInfo[] {
  const needle = query.trim().toLowerCase();
  return skills
    .filter((skill) => needle === "" || skill.name.toLowerCase().includes(needle) || skill.description.toLowerCase().includes(needle))
    .sort((a, b) => RANK[a.source] - RANK[b.source] || a.name.localeCompare(b.name));
}

export interface AgentSkillsViewProps {
  state: ScreenState<BotSkillInfo[]>;
  query: string;
  flips: Flips;
  /** The skill that is open to be read; null: none. */
  open: string | null;
  text: ScreenState<BotSkillText>;
  onRetry: () => void;
  onOpen: (name: string | null) => void;
  onRetryText: () => void;
  onSwitch: (skill: BotSkillInfo, on: boolean) => unknown;
}

function Reader({ name, text, onClose, onRetry }: { name: string; text: ScreenState<BotSkillText>; onClose: () => void; onRetry: () => void }) {
  const now = useNow();
  const data = text.data?.name === name ? text.data : null;
  return (
    <BottomSheet title={own(name)} subtitle={data?.updated_at ? formatAgo(data.updated_at, now) : undefined} onClose={onClose}>
      {data ? (
        <GroupCard>
          <RichText text={bodyOf(data.text)} />
        </GroupCard>
      ) : text.error ? (
        <Notice tone="danger" title="The skill did not load" action={{ label: "Try again", onPress: onRetry }}>
          {text.error.message}
        </Notice>
      ) : (
        <Skeleton label="Loading the skill" shape="text" rows={6} slow={text.slow} />
      )}
    </BottomSheet>
  );
}

export function AgentSkillsView({ state, query, flips, open, text, onRetry, onOpen, onRetryText, onSwitch }: AgentSkillsViewProps) {
  const { data } = state;
  if (state.status === "loading") {
    return (
      <GroupCard>
        <Skeleton label="Loading the skills" rows={6} slow={state.slow} />
      </GroupCard>
    );
  }
  if (data === null) {
    return (
      <Notice tone="danger" title="The skills did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.error?.message ?? "The computer did not answer."}
      </Notice>
    );
  }
  const isOn = (skill: BotSkillInfo) => flips[skillKey(skill)] ?? skill.enabled;
  const found = foundSkills(data, query);
  const count = skillsOn(data, flips);
  return (
    <Stack gap={4}>
      <Text tone="muted" announce>{`${count.on} of ${plural(count.of, "skill")} on`}</Text>
      {data.length === 0 ? (
        <GroupCard>
          <Text tone="muted">This agent has no skills.</Text>
        </GroupCard>
      ) : found.length === 0 ? (
        <PaneHint icon="search" title="No skill matches">
          Change the search to see every skill.
        </PaneHint>
      ) : (
        <GroupList
          label="Skills"
          rows={found.map((skill) => {
            const why = skill.overridden ? OVERRIDDEN_WORD[skill.overridden] : skill.blocked_reason;
            return {
              id: skillKey(skill),
              title: own(skill.name),
              second: own(skill.description),
              meta: <Parts items={[SOURCE_WORD[skill.source], why]} />,
              wrap: true,
              muted: why !== null,
              mark: skill.new ? <Badge label="New" tone="info" /> : undefined,
              openLabel: "Read the skill",
              onPress: skill.overridden === null ? () => onOpen(skill.name) : undefined,
              action: skill.overridden === null ? <RowSwitch label={own(skill.name)} checked={isOn(skill)} disabled={skill.blocked_reason !== null} onChange={(on) => onSwitch(skill, on)} /> : undefined,
            };
          })}
        />
      )}
      {open === null ? null : <Reader name={open} text={text} onClose={() => onOpen(null)} onRetry={onRetryText} />}
    </Stack>
  );
}

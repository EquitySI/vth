import type { BotProfile, SkillRow } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, EmptyState, Notice, RowList, Skeleton, Stack, Text, type RowItem } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { PAGE, type BotDetailUi } from "./botDetail";
import { SOURCE_LABEL, sortedSkills } from "./format";

// The skills a bot sees (Spec 39 sections 2.5 and 7): its own, the shared ones and the built-in ones of its role,
// each with where it comes from. A skill that does not parse is listed with its problem and is not used.

export interface SkillsTabProps {
  profile: ScreenState<BotProfile | null>;
  ui: BotDetailUi;
  onRetry: () => void;
  onMore: () => void;
}

export function skillRow(skill: SkillRow): RowItem {
  return {
    id: `${skill.source}:${skill.name}`,
    primary: (
      <Text variant="mono" weight="medium">
        {skill.name}
      </Text>
    ),
    secondary: skill.valid ? skill.description : <Text size="sm" tone="danger">{`Not used: ${skill.problem ?? "SKILL.md is not valid."}`}</Text>,
    trailing: (
      <>
        {skill.valid ? null : <Badge label="Invalid" tone="danger" />}
        <Badge label={SOURCE_LABEL[skill.source]} tone={skill.source === "own" ? "info" : "muted"} quiet />
      </>
    ),
  };
}

export function SkillList({ skills, limit, onMore }: { skills: readonly SkillRow[]; limit: number; onMore: () => void }) {
  const sorted = sortedSkills(skills);
  const shown = sorted.slice(0, limit);
  const more = sorted.length - shown.length;
  return (
    <Stack gap={3}>
      <RowList label="Skills" items={shown.map(skillRow)} />
      {more > 0 ? (
        <Stack gap={2} align="start">
          <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(sorted.length)} skills`}</Text>
          <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={onMore} />
        </Stack>
      ) : null}
    </Stack>
  );
}

export function SkillsTab({ profile, ui, onRetry, onMore }: SkillsTabProps) {
  if (profile.status === "loading") {
    return <Skeleton label="Loading the skills" rows={5} slow={profile.slow} />;
  }
  const data = profile.data;
  if (data === null) {
    return (
      <Notice tone="danger" title="The skills did not load" action={{ label: "Try again", onPress: onRetry }}>
        {profile.error?.message ?? "The PC did not answer."}
      </Notice>
    );
  }
  const invalid = data.skills.filter((skill) => !skill.valid).length;
  return (
    <Stack gap={3}>
      <Text tone="muted">An own skill replaces a shared or built-in one of the same name. Shared skills reach every bot; built-in ones come with the bot's role.</Text>
      {invalid > 0 ? (
        <Notice tone="warning" title={invalid === 1 ? "One skill is not valid" : `${invalid} skills are not valid`}>
          A skill whose SKILL.md does not parse is listed with its problem and is not given to the bot.
        </Notice>
      ) : null}
      {data.skills.length === 0 ? (
        <EmptyState icon="puzzle" title="No skills" headingLevel={2}>
          Add one to this bot's .agents/skills folder, or ask the bot to write one.
        </EmptyState>
      ) : (
        <SkillList skills={data.skills} limit={ui.limits.skills} onMore={onMore} />
      )}
    </Stack>
  );
}

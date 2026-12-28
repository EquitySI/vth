import type { SkillRow } from "../../design/contract/bots";
import { Badge, Button, RowList, Stack, Text, type RowItem } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { PAGE } from "./botDetail";
import { SOURCE_LABEL, sortedSkills } from "./format";

// The skills an agent sees (Spec 39 sections 2.5 and 7): its own, the shared ones and the built-in ones of its role,
// each with where it comes from, as its settings list them. A skill that does not parse is listed with its problem and is
// not used.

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

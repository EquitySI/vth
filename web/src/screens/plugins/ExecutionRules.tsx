import type { CatalogEntryText, ExecutionRule } from "../../api/plugins";
import { Badge, Heading, Skeleton, Stack, Table, Text, type Column } from "../../design/primitives";
import type { Resource } from "../shared/resource";

// The rules of an execution profile on its detail page (FINAL-7609): one row for each field of its file, in the words of the
// server, each marked hard or aim. The words of a mark stand under the table, never in its colour alone. The server answers
// no rules when it cannot read the file of this version, and a vth from before it learned to read one has no such answer:
// both are said in the same words.

export const RULES_UNREAD = "The rules cannot be read here.";
export const RULES_NOTE = "A hard rule is never broken. An aim is what is tried, and an order may miss it.";

const MARK = { hard: { label: "Hard", tone: "warning", icon: "lock" }, aim: { label: "Aim", tone: "info", icon: "sliders" } } as const;

const COLUMNS: Column<ExecutionRule>[] = [
  {
    key: "field",
    header: "Field",
    primary: true,
    cell: (rule) => (
      <Text variant="mono" verbatim>
        {rule.field}
      </Text>
    ),
  },
  { key: "text", header: "Rule", cell: (rule) => <Text>{rule.text}</Text> },
  {
    key: "kind",
    header: "Hard or aim",
    // A mark of a later vth is shown as the word it is: it is never taken for one of the two.
    cell: (rule) => (Object.hasOwn(MARK, rule.kind) ? <Badge {...MARK[rule.kind]} /> : <Text verbatim>{rule.kind}</Text>),
  },
];

export function ExecutionRules({ name, entry, rules }: { name: string; entry: Pick<Resource<CatalogEntryText>["state"], "data" | "error">; rules: readonly ExecutionRule[] | null }) {
  return (
    <Stack gap={2}>
      <Heading level={2}>Rules</Heading>
      {entry.data === null && !entry.error ? (
        <Skeleton label="Loading the rules" shape="text" rows={3} />
      ) : rules === null || rules.length === 0 ? (
        <Text tone="muted">{RULES_UNREAD}</Text>
      ) : (
        <>
          <Table label={`Rules of ${name}`} columns={COLUMNS} rows={[...rules]} rowKey={(rule) => rule.field} dense />
          <Text size="sm" tone="muted">
            {RULES_NOTE}
          </Text>
        </>
      )}
    </Stack>
  );
}

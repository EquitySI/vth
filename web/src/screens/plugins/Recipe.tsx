import type { CatalogItem, EntryRecipe, RecipeRequest } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { Heading, Stack, Table, Text, type Column } from "../../design/primitives";

// What a dataset recipe downloads (FINAL-6704): one row per request, as the server read it from the `dataset.json` of the
// version on the page. How many symbols a group has is not known here: only its source lists them, when the recipe runs.

/** How many symbols of one request the table names. */
export const SYMBOLS_SHOWN = 8;

type Row = RecipeRequest & { at: number };

const mono = (text: string) => (
  <Text variant="mono" verbatim>
    {text}
  </Text>
);

const COLUMNS: Column<Row>[] = [
  { key: "source", header: "Source", primary: true, cell: (row) => mono(row.source) },
  { key: "market", header: "Market", cell: (row) => mono(row.market) },
  { key: "interval", header: "Interval", cell: (row) => mono(row.interval) },
  { key: "symbols", header: "Symbols", wide: true, cell: (row) => <Symbols row={row} /> },
  { key: "start", header: "Start", cell: (row) => <Text variant="number">{row.start}</Text> },
];

function Symbols({ row }: { row: Row }) {
  if (row.group !== null) {
    return <Text>{`group ${row.group}`}</Text>;
  }
  const more = row.symbols.length - SYMBOLS_SHOWN;
  return (
    <Stack direction="row" gap={1} align="baseline" wrap>
      {mono(row.symbols.slice(0, SYMBOLS_SHOWN).join(", "))}
      {more > 0 ? <Text tone="muted">{`and ${more} more`}</Text> : null}
    </Stack>
  );
}

/** The table alone: the review of a dataset shows it too. */
export function RecipeTable({ label, recipe }: { label: string; recipe: EntryRecipe }) {
  return <Table label={label} columns={COLUMNS} rows={recipe.requests.map((request, at) => ({ ...request, at }))} rowKey={(row) => String(row.at)} dense />;
}

export function Recipe({ item, recipe }: { item: CatalogItem; recipe: EntryRecipe }) {
  const downloads = recipe.requests.length;
  const hosts = recipe.hosts.length;
  return (
    <Stack gap={2}>
      <Heading level={2}>Recipe</Heading>
      <Text size="sm" tone="muted">{`${downloads} ${downloads === 1 ? "download" : "downloads"} from ${hosts} ${hosts === 1 ? "host" : "hosts"}. Live feeds are never started.`}</Text>
      <RecipeTable label={`Recipe of ${shownName(item.id, item.tier)}`} recipe={recipe} />
    </Stack>
  );
}

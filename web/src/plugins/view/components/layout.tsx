import { useState } from "react";
import { Stack } from "../../../design/primitives";
import { useT } from "../i18n";
import { Tabs } from "../parts/tabs";
import { ViewGrid } from "../parts/viewtext";
import { childPath, drawChildren, type RenderCtx, type Registry } from "../registry";
import { pick } from "../tones";
import type { ViewNodeOf } from "../types";

// Stack, Row, Grid and Tabs: where a view's parts sit. Every child is drawn through ctx.draw, so a part that fails is a notice and
// not a blank page. A prop of the plugin picks one of the host's own values (`pick`): nothing it sends reaches a style.

const GAPS = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6 } as const;
const STACK_ALIGN = { start: "start", center: "center", end: "end", stretch: "stretch" } as const;
const ROW_ALIGN = { start: "start", center: "center", end: "end", baseline: "baseline" } as const;
const JUSTIFY = { start: "start", between: "between", end: "end" } as const;
const COLUMNS = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6 } as const;

/** The tabs: the host keeps which one is open (no event goes to the plugin), and only the open panel is drawn. A key that is no longer
 * in the list falls back to `initial`, then to the first. */
function ViewTabs({ node, ctx, path }: { node: ViewNodeOf<"Tabs">; ctx: RenderCtx; path: string }) {
  const t = useT();
  const { tabs, initial } = node.props;
  const first = tabs.find((tab) => tab.key === initial)?.key ?? tabs[0]?.key ?? "";
  const [chosen, choose] = useState<string | null>(null);
  const active = tabs.some((tab) => tab.key === chosen) ? (chosen as string) : first;
  const at = Math.max(0, tabs.findIndex((tab) => tab.key === active));
  const panel = node.children[at];
  return (
    <Tabs label={t("View tabs")} tabs={tabs.map((tab) => ({ id: tab.key, label: tab.title }))} active={active} onSelect={choose} fit>
      {panel ? ctx.draw(panel, childPath(path, at)) : null}
    </Tabs>
  );
}

export const LAYOUT_RENDERERS: Pick<Registry, "Stack" | "Row" | "Grid" | "Tabs"> = {
  Stack: (node, ctx, path) => (
    <Stack gap={pick(GAPS, node.props.gap, 3)} align={pick(STACK_ALIGN, node.props.align, "stretch")}>
      {drawChildren(node, ctx, path)}
    </Stack>
  ),
  Row: (node, ctx, path) => (
    <Stack
      direction="row"
      gap={pick(GAPS, node.props.gap, 3)}
      align={pick(ROW_ALIGN, node.props.align, "center")}
      justify={pick(JUSTIFY, node.props.justify, "start")}
      wrap={node.props.wrap === true}
    >
      {drawChildren(node, ctx, path)}
    </Stack>
  ),
  Grid: (node, ctx, path) => (
    <ViewGrid columns={pick(COLUMNS, node.props.columns, 1)} gap={pick(GAPS, node.props.gap, 3)}>
      {drawChildren(node, ctx, path)}
    </ViewGrid>
  ),
  Tabs: (node, ctx, path) => <ViewTabs node={node} ctx={ctx} path={path} />,
};

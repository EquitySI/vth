import { useMemo, type ReactNode } from "react";
import { validateView } from "../viewSchema";
import { NodeBoundary } from "./NodeBoundary";
import { Verbatim } from "./parts/viewparts";
import { RENDERERS, type RenderCtx } from "./registry";
import type { ViewEvent, ViewNode, ViewNodeOf } from "./types";

// <ViewRenderer>: draws a tree that `validateView` (`../viewSchema.ts`) accepted, with the closed registry and the host's own parts
// only. It does not trust the tree all the same: each node is checked against the schema again, on its own (its children stand in as
// empty texts and are checked when they are drawn), and a node that breaks a rule draws as its boundary's notice, never its props. The
// plugin's words never reach the translator (`Verbatim`); the host's own words are written by the parts that need them. Keys are the
// node's own `key`, or its path, so a tree that updates keeps what it can (the open tab).

export interface ViewRendererProps {
  tree: unknown;
  /** A control was pressed. */
  send: (event: ViewEvent) => void;
  /** Controls whose event was sent and not answered yet. */
  pending?: ReadonlySet<string> | undefined;
  /** Controls that have waited 3 s. */
  noAnswer?: ReadonlySet<string> | undefined;
}

const NONE: ReadonlySet<string> = new Set();
const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const STAND_IN = { t: "Text", props: { text: "" } };

/** The node as a renderer takes it, or null when it is not one: a name of the registry, and props the schema allows. */
export function typed(node: unknown): ViewNodeOf | null {
  if (!isObject(node) || typeof node.t !== "string" || !Object.hasOwn(RENDERERS, node.t)) return null;
  const children = node.children;
  if (validateView(Array.isArray(children) ? { ...node, children: children.map(() => STAND_IN) } : node).length > 0) return null;
  return { t: node.t, key: node.key, props: node.props ?? {}, children: children ?? [] } as unknown as ViewNodeOf;
}

export function ViewRenderer({ tree, send, pending = NONE, noAnswer }: ViewRendererProps) {
  const ctx = useMemo<RenderCtx>(() => {
    const context: RenderCtx = {
      send,
      pending,
      noAnswer,
      draw(node, path) {
        const found = typed(node);
        const render = found ? (RENDERERS as unknown as Record<string, (node: ViewNodeOf, ctx: RenderCtx, path: string) => ReactNode>)[found.t] : undefined;
        return (
          <NodeBoundary key={found?.key ?? path} node={node}>
            {found && render ? render(found, context, path) : <Unknown />}
          </NodeBoundary>
        );
      },
    };
    return context;
  }, [send, pending, noAnswer]);
  return <Verbatim>{ctx.draw(tree as ViewNode, "")}</Verbatim>;
}

/** Not a node of the registry: a tree that was not validated. It draws as the boundary's notice. */
function Unknown(): ReactNode {
  throw new Error("Unknown component");
}

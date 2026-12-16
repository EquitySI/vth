import type { ReactNode } from "react";
import { CHART_RENDERERS } from "./components/charts";
import { CONTROL_RENDERERS } from "./components/controls";
import { DATA_RENDERERS } from "./components/data";
import { LAYOUT_RENDERERS } from "./components/layout";
import { TEXT_RENDERERS } from "./components/text";
import type { ViewComponent, ViewEvent, ViewNode, ViewNodeOf } from "./types";

// The registry: the name of a component to the function that draws it. A plugin cannot add a name: the table is closed, and a tree
// whose `t` is not a key of it never reaches here (`validateView` refuses it first; the renderer refuses it again). Every renderer
// draws through the host's own parts only, and draws its children through `ctx.draw` so each one has its own error boundary.

/** What a renderer may use of the host. */
export interface RenderCtx {
  /** A control pressed: the host sends `view.event {key, value}` to the plugin. */
  send(event: ViewEvent): void;
  /** The keys of the controls whose event was sent and whose answer (the next tree) has not come. */
  pending: ReadonlySet<string>;
  /** The keys of the controls that have been pending for 3 s: the plugin did not answer. */
  noAnswer?: ReadonlySet<string> | undefined;
  /** Draw a child at its path (`/children/2`). Draw every child this way, never by calling a renderer. */
  draw(node: ViewNode, path: string): ReactNode;
}

export type RenderFn<T extends ViewComponent> = (node: ViewNodeOf<T>, ctx: RenderCtx, path: string) => ReactNode;
export type Registry = { [T in ViewComponent]: RenderFn<T> };

export const RENDERERS: Registry = {
  ...LAYOUT_RENDERERS,
  ...TEXT_RENDERERS,
  ...DATA_RENDERERS,
  ...CHART_RENDERERS,
  ...CONTROL_RENDERERS,
};

/** The path of child `index` of the node at `path`: `/children/2`, `/children/2/children/0`. */
export const childPath = (path: string, index: number): string => `${path}/children/${index}`;

/** The children of a node, each drawn at its own path. */
export const drawChildren = (node: { children?: ViewNode[] | undefined }, ctx: RenderCtx, path: string): ReactNode[] =>
  (Array.isArray(node.children) ? node.children : []).map((child, index) => ctx.draw(child, childPath(path, index)));

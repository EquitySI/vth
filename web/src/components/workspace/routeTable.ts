import { useContext, useMemo } from "react";
import { UNSAFE_DataRouterContext, type RouteObject } from "react-router-dom";
import { SECTION_IDS, type ViewHandle } from "../../screens/workspace/places";

// What the shell reads of the route table (Spec 16 section 13.1): the sidebar and the palette list exactly the routes
// that have a `handle`, so a package that adds a route in its own `web/src/routes/<area>.tsx` adds its sidebar entry
// and its palette entry with it.

export type { ViewHandle };

/** A route with a handle: its address and what it says of itself. */
export interface ViewEntry extends ViewHandle {
  address: string;
}

export interface RouteTable {
  /** The views of the sidebar, each in the place its `order` gives. */
  views: ViewEntry[];
  /** Every path of the table, with its parameters as `:name`: which screens exist. */
  paths: string[];
}

export const isHandle = (value: unknown): value is ViewHandle => {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const handle = value as Record<string, unknown>;
  return (
    (SECTION_IDS as readonly unknown[]).includes(handle.section) &&
    typeof handle.view === "string" &&
    typeof handle.label === "string" &&
    typeof handle.order === "number" &&
    (handle.tab === undefined || handle.tab === false)
  );
};

const join = (parent: string, path: string | undefined): string => {
  if (path === undefined || path === "") {
    return parent;
  }
  return path.startsWith("/") ? path : `${parent.replace(/\/$/, "")}/${path}`;
};

/** The views and the paths of a route table, found through its children. */
export function routeTableOf(routes: readonly RouteObject[]): RouteTable {
  const table: RouteTable = { views: [], paths: [] };
  const walk = (list: readonly RouteObject[], parent: string) => {
    for (const route of list) {
      const path = join(parent, route.path);
      if (route.path !== undefined && route.path !== "*") {
        table.paths.push(path);
        if (isHandle(route.handle)) {
          table.views.push({ ...route.handle, address: path });
        }
      }
      if (route.children) {
        walk(route.children, path);
      }
    }
  };
  walk(routes, "/");
  return table;
}

/** Whether a screen exists at this address: a path of the table, with `:name` matching one segment. */
export function hasScreen(table: RouteTable, address: string): boolean {
  const at = address.indexOf("?");
  const path = at === -1 ? address : address.slice(0, at);
  const parts = path.split("/");
  return table.paths.some((pattern) => {
    const wanted = pattern.split("/");
    return wanted.length === parts.length && wanted.every((part, index) => part.startsWith(":") || part === parts[index]);
  });
}

export const isPluginsPath = (path: string): boolean => path === "/plugins" || path.startsWith("/plugins/");

/** The table without the pages of Plugins (`/plugins` and `/plugins/:owner/:name`): what a phone or a tablet lists and opens. */
export function withoutPlugins(table: RouteTable): RouteTable {
  return { views: table.views.filter((view) => !isPluginsPath(view.address)), paths: table.paths.filter((path) => !isPluginsPath(path)) };
}

/** The route table the app was mounted with, read from its router: a package that adds a route to its own file adds its
 * sidebar entry with it, and nothing here lists a view by hand. */
export function useRouteTable(): RouteTable {
  const router = useContext(UNSAFE_DataRouterContext)?.router;
  const routes = router?.routes;
  return useMemo(() => routeTableOf((routes ?? []) as RouteObject[]), [routes]);
}

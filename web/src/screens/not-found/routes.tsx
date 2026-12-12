import type { RouteObject } from "react-router-dom";
import { NotFound, RouteError } from "./NotFound";

/**
 * The route table with the answers for what no screen answers: inside the layout, a catch-all route for any address no
 * route matches, and an `errorElement` for a route that throws, so the sidebar stays. The layout's own errors reach
 * the `errorElement` above it. A route that is not under a layout is returned as it is.
 */
export function withNotFound(routes: readonly RouteObject[]): RouteObject[] {
  return routes.map((route) => {
    if (!route.children) {
      return route;
    }
    return {
      ...route,
      errorElement: <RouteError />,
      children: [{ errorElement: <RouteError />, children: [...route.children, { path: "*", element: <NotFound /> }] }],
    } as RouteObject;
  });
}

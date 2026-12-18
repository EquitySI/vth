import type { ReactNode } from "react";
import { Navigate, useLocation, type RouteObject } from "react-router-dom";
import { RENAMED_PATHS, renamedAddress } from "../screens/workspace/renamed";

/** The page of an old address: it replaces itself with the address the page is served at now, its query and fragment
 * kept. `page` is drawn where the address is not an old one (Settings, whose `?section=` became `?tab=`). */
export function Renamed({ page = null }: { page?: ReactNode }) {
  const location = useLocation();
  const to = renamedAddress(`${location.pathname}${location.search}${location.hash}`);
  return to === null ? page : <Navigate to={to} replace />;
}

// The old addresses (UX-08c): each one sends on to the new tree; Settings is in system.tsx.
export const redirectRoutes: RouteObject[] = RENAMED_PATHS.map((path) => ({ path, element: <Renamed /> }));

import type { RouteObject } from "react-router-dom";
import { Overview } from "../pages/Overview";

export const homeRoutes: RouteObject[] = [{ path: "/", element: <Overview /> }];

import type { RouteObject } from "react-router-dom";
import { Profiles } from "../pages/Profiles";

export const profilesRoutes: RouteObject[] = [{ path: "/profiles", element: <Profiles /> }];

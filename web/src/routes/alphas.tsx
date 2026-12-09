import type { RouteObject } from "react-router-dom";
import { Alphas } from "../pages/Alphas";
import { NewAlpha } from "../pages/NewAlpha";
import { Studio } from "../pages/Studio";

export const alphasRoutes: RouteObject[] = [
  { path: "/alphas", element: <Alphas /> },
  { path: "/alphas/new", element: <NewAlpha /> },
  { path: "/alphas/:name", element: <Studio /> },
];

import type { RouteObject } from "react-router-dom";
import { Bots } from "../pages/Bots";
import { BotWorkspace } from "../pages/BotWorkspace";

export const botsRoutes: RouteObject[] = [
  { path: "/bots", element: <Bots /> },
  { path: "/bots/:id", element: <BotWorkspace /> },
];

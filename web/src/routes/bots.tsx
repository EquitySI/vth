import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Bots } from "../pages/Bots";
import { BotWorkspace } from "../pages/BotWorkspace";

export const botsRoutes: RouteObject[] = [
  { path: "/bots", element: <Bots />, handle: { section: "bots", view: "bots", label: "All bots", order: 1 } satisfies ViewHandle },
  { path: "/bots/:id", element: <BotWorkspace /> },
];

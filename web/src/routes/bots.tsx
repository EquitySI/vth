import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Bots } from "../pages/Bots";
import { BotWorkspace } from "../pages/BotWorkspace";

// The agents (the app's bots, whose screens keep their names): the list and one agent's page.
export const botsRoutes: RouteObject[] = [
  { path: "/agents", element: <Bots />, handle: { section: "agents", view: "agents", label: "Agents", order: 1 } satisfies ViewHandle },
  { path: "/agents/:id", element: <BotWorkspace /> },
];

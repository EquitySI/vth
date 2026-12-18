import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Chat } from "../pages/Chat";

// Chat belongs to Agents and has no tab of its own: it opens from an agent and from the dock.
export const chatRoutes: RouteObject[] = [
  { path: "/chat", element: <Chat />, handle: { section: "agents", view: "chat", label: "Chat", order: 3, tab: false } satisfies ViewHandle },
];

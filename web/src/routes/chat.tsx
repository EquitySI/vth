import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Chat } from "../pages/Chat";

export const chatRoutes: RouteObject[] = [
  { path: "/chat", element: <Chat />, handle: { section: "bots", view: "chat", label: "Chat", order: 2 } satisfies ViewHandle },
];

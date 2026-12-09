import type { RouteObject } from "react-router-dom";
import { Chat } from "../pages/Chat";

export const chatRoutes: RouteObject[] = [{ path: "/chat", element: <Chat /> }];

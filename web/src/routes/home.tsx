import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Examples } from "../pages/Examples";
import { Overview } from "../pages/Overview";

export const homeRoutes: RouteObject[] = [
  { path: "/", element: <Overview />, handle: { section: "home", view: "overview", label: "Overview", order: 1 } satisfies ViewHandle },
  // Generate examples asks over Home (S-35): `/examples/generate`, the design's address of it, is Home with the question
  // asked; it is not a view of the sidebar (Spec 16 section 13.1). `/examples` stays the screen for the links that name it.
  { path: "/examples", element: <Examples /> },
  { path: "/examples/generate", element: <Overview ask /> },
];

import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { ResearchSummary } from "../pages/ResearchSummary";

// The first view of Research: its summary, where the section opens.
export const researchRoutes: RouteObject[] = [
  { path: "/research/summary", element: <ResearchSummary />, handle: { section: "research", view: "summary", label: "Summary", order: 1 } satisfies ViewHandle },
];

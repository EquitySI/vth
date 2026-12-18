import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { BookForm } from "../pages/BookForm";
import { Optimize } from "../pages/Optimize";
import { RunDetail } from "../pages/RunDetail";
import { Runs } from "../pages/Runs";

export const runsRoutes: RouteObject[] = [
  { path: "/research/optimize", element: <Optimize />, handle: { section: "research", view: "optimize", label: "Optimize", order: 4 } satisfies ViewHandle },
  { path: "/research/optimize/:id", element: <Optimize /> },
  { path: "/research/runs", element: <Runs />, handle: { section: "research", view: "runs", label: "Runs", order: 3 } satisfies ViewHandle },
  // The book backtest opens from Runs, Profiles and the palette: an address of Runs, not a tab (Spec 16 section 13.1).
  { path: "/research/runs/book", element: <BookForm /> },
  { path: "/research/runs/:id", element: <RunDetail /> },
];

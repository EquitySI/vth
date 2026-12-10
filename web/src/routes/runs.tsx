import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { BookForm } from "../pages/BookForm";
import { Optimize } from "../pages/Optimize";
import { RunDetail } from "../pages/RunDetail";
import { Runs } from "../pages/Runs";

export const runsRoutes: RouteObject[] = [
  { path: "/optimize", element: <Optimize />, handle: { section: "research", view: "optimize", label: "Optimize", order: 4 } satisfies ViewHandle },
  { path: "/optimize/:id", element: <Optimize /> },
  { path: "/runs", element: <Runs />, handle: { section: "research", view: "runs", label: "Runs", order: 3 } satisfies ViewHandle },
  // The book backtest opens from Runs, Profiles and the palette: an address of Runs, not a view of the sidebar (Spec 16 section 13.1).
  { path: "/runs/book", element: <BookForm /> },
  { path: "/runs/:id", element: <RunDetail /> },
];

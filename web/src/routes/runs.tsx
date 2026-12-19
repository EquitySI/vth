import { useMemo } from "react";
import { useNavigate, useSearchParams, type RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { BookForm } from "../pages/BookForm";
import { Optimize } from "../pages/Optimize";
import { RunDetail } from "../pages/RunDetail";
import { Runs } from "../pages/Runs";
import { createCompareApi } from "../screens/compare/client";
import { Compare } from "../screens/compare/Compare";
import { appAddress } from "../screens/runs/links";

const nowIso = () => new Date().toISOString();

/** Compare (`/research/runs/compare?ids=a,b`): the runs side by side as a page of Runs, a link to it kept whole. The Runs
 * list opens the same view as its dialog (`?compare=`). */
export function RunsCompare() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const api = useMemo(() => createCompareApi(), []);
  const ids = (params.get("ids") ?? "").split(",").filter((id) => id !== "");
  return <Compare api={api} ids={ids} now={nowIso} onNavigate={(to) => navigate(appAddress(to))} />;
}

export const runsRoutes: RouteObject[] = [
  { path: "/research/optimize", element: <Optimize />, handle: { section: "research", view: "optimize", label: "Optimize", order: 4 } satisfies ViewHandle },
  { path: "/research/optimize/:id", element: <Optimize /> },
  { path: "/research/runs", element: <Runs />, handle: { section: "research", view: "runs", label: "Runs", order: 3 } satisfies ViewHandle },
  // The book backtest opens from Runs, Profiles and the palette: an address of Runs, not a tab (Spec 16 section 13.1).
  { path: "/research/runs/book", element: <BookForm /> },
  { path: "/research/runs/compare", element: <RunsCompare /> },
  { path: "/research/runs/:id", element: <RunDetail /> },
];

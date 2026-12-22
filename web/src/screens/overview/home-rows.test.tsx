import { fireEvent, render, screen, within } from "@testing-library/react";
import { isValidElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { viewOfStatus } from "../../api/examples";
import type { AlertsCounts } from "../../design/contract/alerts";
import type { ExamplesApi, ExamplesResult, OverviewApi, PaperSummary } from "../../design/contract/overview";
import { UpdatingMark } from "../../design/primitives";
import { Overview as OverviewPage } from "../../pages/Overview";
import { homeRoutes } from "../../routes/home";
import { examplesFlow } from "../generate-examples/flow";
import { NowProvider } from "../shared/clock";
import { Overview } from "./Overview";

// The Home rows of the shell (SH-29 to SH-32): the figures are the design's FigureStrip, the latest runs card opens Runs
// from its Open link, Paper opens the paper runs, Generate examples asks over Home and its words say agents.

const NOW = new Date("2026-12-10T12:00:00Z");
const PAPER: PaperSummary = { state: "running", session_id: "p_1", alpha: "demo_momentum", equity: 8578.57, drawdown: -0.1709, last_bar: "2026-12-10T11:00:00Z" };
const status = () => viewOfStatus({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null });

function api(over: Partial<OverviewApi> = {}): OverviewApi & { alerts: () => Promise<AlertsCounts> } {
  const examples: ExamplesApi = { status: async () => status(), generate: vi.fn(() => new Promise<ExamplesResult>(() => undefined)) };
  return {
    alerts: async () => ({ unread: 0, worst: null, newest: null }),
    counts: async () => ({ alphas: 1, runs: 1, datasets: 1 }),
    recentRuns: async () => [],
    paper: async () => PAPER,
    live: async () => [],
    jobs: async () => ({ running: 0, queued: 0 }),
    examples,
    ...over,
  };
}

function home(props: { ask?: boolean; source?: OverviewApi & { alerts: () => Promise<AlertsCounts> } } = {}) {
  const open = vi.fn();
  render(
    <NowProvider now={NOW}>
      <UpdatingMark />
      <Overview api={props.source ?? api()} now={() => NOW.toISOString()} onOpen={open} onShowJobs={vi.fn()} ask={props.ask} />
    </NowProvider>,
  );
  return open;
}

beforeEach(() => {
  examplesFlow.dispatch({ type: "reset" });
  examplesFlow.pending = null;
});

describe("Home rows", () => {
  it("SH-29: the figures are the FigureStrip list and Latest runs opens Runs from its Open link", async () => {
    const open = home();
    const strip = await screen.findByRole("list", { name: "Now" });
    expect(strip.tagName).toBe("UL");
    expect(strip).toHaveAttribute("data-platform");
    fireEvent.click(screen.getByRole("button", { name: /^Open\b.*Runs/ }));
    expect(open).toHaveBeenCalledWith("/research/runs");
  });

  it("SH-30: Paper opens the paper runs", async () => {
    const open = home();
    const strip = await screen.findByRole("list", { name: "Now" });
    fireEvent.click(within(strip).getByRole("button", { name: /^Paper/ }));
    expect(open).toHaveBeenCalledWith("/research/runs?kind=paper");
  });

  it("SH-31: /examples/generate asks over Home, once", async () => {
    const open = home({ ask: true, source: api({ counts: async () => ({ alphas: 0, runs: 0, datasets: 0 }) }) });
    expect(await screen.findByRole("dialog", { name: "Generate examples" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Home" })).toBeInTheDocument();
    expect(open).not.toHaveBeenCalled();
  });

  it("SH-32: the empty Home speaks of agents, not bots", async () => {
    home({ source: api({ counts: async () => ({ alphas: 0, runs: 0, datasets: 0 }) }) });
    await screen.findByText("Nothing here yet.");
    expect(document.body.textContent).toMatch(/runs and agents/);
    expect(document.body.textContent).not.toMatch(/\bbots?\b/i);
  });

  it("SH-31: the route /examples/generate is Home asking", () => {
    const route = homeRoutes.find((entry) => entry.path === "/examples/generate");
    expect(isValidElement(route?.element) && route.element.type === OverviewPage && (route.element.props as { ask?: boolean }).ask).toBe(true);
  });
});

describe("SH-28: the Examples page has the status line of every page", () => {
  it("draws the Updating mark's status place", async () => {
    const { Examples } = await import("../../pages/Examples");
    const { MemoryRouter } = await import("react-router-dom");
    render(
      <MemoryRouter>
        <Examples />
      </MemoryRouter>,
    );
    expect(document.querySelector("[role='status'][class*='_place_']")).not.toBeNull();
  });
});

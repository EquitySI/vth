import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { routeTableOf } from "../../components/workspace/routeTable";
import { loadSidebar } from "../../components/workspace/useSidebar";
import type { JobRow, ShellView } from "../../design/contract/workspace";
import { translate } from "../../i18n/translate";
import { I18nProvider } from "../../lib/i18n";
import { areaRoutes } from "../../routes";
import { fullState } from "../shared/state";
import { PICKER_VIEWS, sectionsOf } from "./places";
import { boardPage, renamedAddress } from "./renamed";
import { systemMenu } from "./systemMenu";
import { WorkspaceView, onChatPage, type WorkspaceViewProps } from "./WorkspaceView";

// The gap rows of the workspace view (P1b): the Paper chip's target (SH-05), New agent (SH-07), the dock toggle on every
// chat surface (SH-09), the system menu (SH-11), "Schedules views" in Vietnamese (SH-12), the dock's name (SH-22), the
// views with the period picker (SH-35) and the old board addresses (PL-36).

afterEach(cleanup);

const noop = () => undefined;
const sections = sectionsOf(routeTableOf(areaRoutes).views);
const AT = "2026-12-20T10:00:00Z";
const VIEW: ShellView = {
  server: { ok: true, version: "0.3.1" },
  server_name: null,
  jobs: { running: 0, queued: 0 },
  paper: { state: "running", session_id: "p_1" },
  live: { live: 0, halted: 0, needs_auth: 0 },
  accounts: [],
  remote: { running: false, devices_active: 0, pending_codes: 0 },
  alerts: { unread: 0, worst: null, newest: null },
  update: null,
  locale: "en",
  theme: "auto",
};

function draw(address: string, extra: Partial<WorkspaceViewProps> = {}) {
  return render(
    <I18nProvider>
      <MemoryRouter initialEntries={[address]}>
        <WorkspaceView
          address={address}
          shell={fullState(VIEW, AT)}
          bots={fullState([], AT)}
          sections={sections}
          sidebar={loadSidebar()}
          onSidebar={noop}
          narrow={false}
          jobs={fullState<JobRow[]>([], AT)}
          jobsOpen={false}
          onJobsOpen={noop}
          onCancelJob={noop}
          onHaltAsk={noop}
          dockOpen={false}
          onToggleDock={noop}
          onTheme={noop}
          onOpen={noop}
          onPalette={noop}
          onRetry={noop}
          {...extra}
        >
          <main>page</main>
        </WorkspaceView>
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("the top bar", () => {
  it("SH-05: the Paper chip opens the paper runs", () => {
    const onOpen = vi.fn();
    draw("/", { onOpen });
    const chip = screen.getByRole("link", { name: "Paper running" });
    expect(chip).toHaveAttribute("href", "/research/runs?kind=paper");
    fireEvent.click(chip);
    expect(onOpen).toHaveBeenCalledWith("/research/runs?kind=paper");
  });

  it("SH-09: offers the dock on a page, not on Chat nor on an agent's Sessions tab", () => {
    draw("/research/alphas");
    expect(screen.getByRole("button", { name: "Agent Dock" })).toBeInTheDocument();
    cleanup();
    draw("/chat");
    expect(screen.queryByRole("button", { name: /Agent Dock/ })).toBeNull();
    cleanup();
    draw("/agents/father?tab=sessions");
    expect(screen.queryByRole("button", { name: /Agent Dock/ })).toBeNull();
    expect(onChatPage("/agents/father?tab=sessions")).toBe(true);
    expect(onChatPage("/agents/father?tab=profile")).toBe(false);
  });

  it("SH-09: draws no dock on an agent's Sessions tab even when it is open", () => {
    draw("/agents/father?tab=sessions", { dockOpen: true, dock: <p>the dock</p> });
    expect(screen.queryByText("the dock")).toBeNull();
  });

  it("SH-22: names the dock Agent Dock, never Bot Dock", () => {
    draw("/research/alphas", { dockBusy: true });
    expect(screen.getByRole("button", { name: "Agent Dock, an agent is answering" })).toBeInTheDocument();
    expect(document.body.innerHTML).not.toMatch(/Bot Dock/);
  });
});

describe("the left bar", () => {
  it("SH-07: New agent is the link to /agents?new=1, which opens the design's dialog", () => {
    const onOpen = vi.fn();
    draw("/", { onOpen });
    const add = screen.getByRole("link", { name: "New agent" });
    expect(add).toHaveAttribute("href", "/agents?new=1");
    fireEvent.click(add);
    expect(onOpen).toHaveBeenCalledWith("/agents?new=1");
  });
});

describe("the system menu (SH-11)", () => {
  it("has no Jobs: Jobs is reached from Workers and the top bar", () => {
    const pages = systemMenu(VIEW, "auto", "en", "pc").groups.find((group) => group.id === "pages")?.items.map((item) => item.label);
    expect(pages).toEqual(["Settings", "Devices", "Workers", "Plugin manager", "Tutorial"]);
  });

  it("has the theme and the language beside the pages: the app has them in its Settings", () => {
    expect(systemMenu(VIEW, "auto", "en", "pc").groups.map((group) => group.id)).toEqual(["pages", "find", "theme", "language"]);
  });
});

describe("the tabs of Schedules in Vietnamese (SH-12)", () => {
  it("names the tab row", () => {
    expect(translate("Schedules views", "vi")).toBe("Các trang Lịch chạy");
  });
});

describe("the period picker (SH-35)", () => {
  it("is on Summary, Alphas, Strategies and Runs only", () => {
    expect([...PICKER_VIEWS].sort()).toEqual(["alphas", "runs", "strategies", "summary"]);
  });
});

describe("the old addresses (PL-36)", () => {
  it("open the page of the plugin that added a board", () => {
    expect(renamedAddress("/research/boards/usage_cost")).toBe("/plugins/equitysi/usage-cost");
    expect(renamedAddress("/live/boards/market_board?sort=change")).toBe("/plugins/equitysi/market-board");
    expect(renamedAddress("/live/boards/kimnt93.dnse_dashboard#top")).toBe("/plugins/kimnt93/dnse-dashboard#top");
    expect(boardPage("unknown_board")).toBe("/plugins");
    expect(boardPage("../x")).toBe("/plugins");
  });
});

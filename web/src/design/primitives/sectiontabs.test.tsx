// ux07-codemod: skip (the tabs here are a fixture with addresses of their own)
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { SectionHeader, SectionNavProvider, SectionTabs, type SectionNav, type SectionTab } from "./sectiontabs";

const noop = () => undefined;
const tab = (id: string, current: SectionTab["current"] = false, extra: Partial<SectionTab> = {}): SectionTab => ({
  id,
  label: id[0]?.toUpperCase() + id.slice(1),
  href: `/${id}`,
  onPress: noop,
  current,
  ...extra,
});
const TABS = [tab("summary"), tab("alphas"), tab("runs", "page"), tab("optimize")];

describe("the section tabs", () => {
  afterEach(cleanup);

  it("is a navigation of links, the open one marked as the page", () => {
    render(<SectionTabs label="Research views" tabs={TABS} />);
    const nav = screen.getByRole("navigation", { name: "Research views" });
    expect(within(nav).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/summary", "/alphas", "/runs", "/optimize"]);
    expect(within(nav).getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Alphas" })).not.toHaveAttribute("aria-current");
  });

  it("marks a detail's list as the place, not the page", () => {
    render(<SectionTabs label="Research views" tabs={[tab("alphas"), tab("runs", "true")]} />);
    expect(screen.getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "true");
  });

  it("is one stop in the Tab order: the open tab", () => {
    render(<SectionTabs label="Research views" tabs={TABS} />);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("tabindex"))).toEqual(["-1", "-1", "0", "-1"]);
  });

  it("starts at the first tab when none is open", () => {
    render(<SectionTabs label="Research views" tabs={[tab("alphas"), tab("runs")]} />);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("tabindex"))).toEqual(["0", "-1"]);
  });

  it("moves the focus with the arrow keys, around the ends, and with Home and End; the focused tab is the stop", () => {
    render(<SectionTabs label="Research views" tabs={TABS} />);
    const links = screen.getAllByRole("link");
    links[2]?.focus();
    fireEvent.keyDown(links[2] as HTMLElement, { key: "ArrowRight" });
    expect(links[3]).toHaveFocus();
    fireEvent.keyDown(links[3] as HTMLElement, { key: "ArrowRight" });
    expect(links[0]).toHaveFocus();
    fireEvent.keyDown(links[0] as HTMLElement, { key: "ArrowLeft" });
    expect(links[3]).toHaveFocus();
    fireEvent.keyDown(links[3] as HTMLElement, { key: "Home" });
    expect(links[0]).toHaveFocus();
    fireEvent.keyDown(links[0] as HTMLElement, { key: "End" });
    expect(links[3]).toHaveFocus();
    expect(links.map((link) => link.getAttribute("tabindex"))).toEqual(["-1", "-1", "-1", "0"]);
  });

  it("says what a count counts, in words", () => {
    render(<SectionTabs label="Live views" tabs={[tab("accounts", false, { count: { label: "1", hint: "needs sign-in", tone: "warning" } })]} />);
    expect(screen.getByRole("link", { name: /Accounts 1 needs sign-in/ })).toBeInTheDocument();
  });

  it("opens a tab with a plain press, and leaves a press with a modifier to the browser", () => {
    const onPress = vi.fn();
    render(<SectionTabs label="Research views" tabs={[tab("alphas", false, { onPress })]} />);
    fireEvent.click(screen.getByRole("link", { name: "Alphas" }), { ctrlKey: true });
    expect(onPress).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("link", { name: "Alphas" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});

describe("the header of a page of a section", () => {
  afterEach(cleanup);
  const nav: SectionNav = { section: "research", view: "runs", label: "Research views", tabs: TABS };

  it("has the title as the page's heading, the meta line and the actions, then the tabs", () => {
    render(
      <SectionNavProvider value={nav}>
        <SectionHeader title="Runs" meta="42 runs" actions={<button type="button">New book backtest</button>} section="research" view="runs" />
      </SectionNavProvider>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Runs" })).toBeInTheDocument();
    expect(screen.getByText("42 runs")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New book backtest" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Research views" })).toBeInTheDocument();
  });

  it("has no tabs outside a workspace, or for another section's page", () => {
    const { unmount } = render(<SectionHeader title="Runs" section="research" />);
    expect(screen.queryByRole("navigation")).toBeNull();
    unmount();
    render(
      <SectionNavProvider value={nav}>
        <SectionHeader title="Chat" section="agents" />
      </SectionNavProvider>,
    );
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("marks the view the page says it is, when the address says another", () => {
    render(
      <SectionNavProvider value={nav}>
        <SectionHeader title="Alphas" section="research" view="alphas" />
      </SectionNavProvider>,
    );
    expect(screen.getByRole("link", { name: "Alphas" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Runs" })).not.toHaveAttribute("aria-current");
  });

  it("draws the control of a view (the period picker) at the end of the actions, on the page of that view only", () => {
    const withControl: SectionNav = { ...nav, trailing: { views: ["runs", "alphas"], node: <button type="button">Last 7 days</button> } };
    const { unmount } = render(
      <SectionNavProvider value={withControl}>
        <SectionHeader title="Runs" actions={<button type="button">New book backtest</button>} section="research" view="runs" />
      </SectionNavProvider>,
    );
    const buttons = screen.getAllByRole("button").map((button) => button.textContent);
    expect(buttons).toEqual(["New book backtest", "Last 7 days"]);
    unmount();
    // A page that belongs to the view without being its list (a detail) has none, and neither has a view that is not in the list.
    const detail = { ...withControl, tabs: TABS.map((tab) => (tab.id === "runs" ? { ...tab, current: "true" as const } : tab)) };
    render(
      <SectionNavProvider value={detail}>
        <SectionHeader title="r_5a0b9c12" section="research" />
      </SectionNavProvider>,
    );
    expect(screen.queryByRole("button", { name: "Last 7 days" })).toBeNull();
  });

  it("is a second-level heading beside another page", () => {
    render(<SectionHeader title="Alert" level={2} />);
    expect(screen.getByRole("heading", { level: 2, name: "Alert" })).toBeInTheDocument();
  });
});

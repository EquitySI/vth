import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { AppShell } from "./appshell";
import { DeviceProvider } from "./device";
import { Screen } from "./layout";
import { AddButton, BottomSheet, Dot, FloatingBar, GroupList, Monogram, Parts, Section } from "./mobile";

const noop = () => undefined;

afterEach(() => {
  cleanup();
  window.innerWidth = 1024;
});

describe("the large title", () => {
  const draw = (platform: "app" | "pc") =>
    render(
      <DeviceProvider value={{ platform, widthClass: platform === "app" ? "phone" : "tabletWide" }}>
        <Screen title="Bots" large subtitle="As of now" back={{ label: "Back to list", onPress: noop }} dock={<span>floating</span>}>
          body
        </Screen>
      </DeviceProvider>,
    );

  it("marks the app's screen as large and holds what floats", () => {
    draw("app");
    expect(screen.getByRole("main")).toHaveAttribute("data-large");
    expect(screen.getByRole("heading", { level: 1, name: "Bots" })).toBeInTheDocument();
    expect(screen.getByText("floating")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back to list" })).toBeInTheDocument();
  });

  it("is the PC's ordinary header there, with nothing floating", () => {
    draw("pc");
    expect(screen.getByRole("main")).not.toHaveAttribute("data-large");
    expect(screen.queryByText("floating")).toBeNull();
  });

  it("draws the tab's views and the paired PC under the title when the shell lends them", () => {
    window.innerWidth = 390;
    render(
      <AppShell
        destinations={[{ id: "bots", label: "Bots", icon: "bot" }]}
        active="bots"
        onNavigate={noop}
        menu={null}
        viewsUnderTitle
        views={{ label: "Bots views", links: [{ id: "chat", label: "Chat", current: false, href: "/chat", onPress: noop }] }}
        host={{ name: "workstation", word: "Connected", tone: "success" }}
      >
        <Screen title="Bots" large host views>
          body
        </Screen>
      </AppShell>,
    );
    const main = screen.getByRole("main");
    expect(within(main).getByRole("navigation", { name: "Bots views" })).toBeInTheDocument();
    expect(main).toHaveTextContent("workstation · Connected");
    expect(screen.getAllByRole("navigation", { name: "Bots views" })).toHaveLength(1);
  });
});

describe("a section", () => {
  it("names itself with its count and a way to the whole list", () => {
    const onPress = vi.fn();
    render(
      <Section label="Latest runs" count={5} link={{ label: "See all", context: "runs", onPress }}>
        rows
      </Section>,
    );
    expect(screen.getByRole("heading", { level: 2, name: "Latest runs" })).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "See all runs" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});

describe("a grouped list", () => {
  it("makes the whole row one target, with its own control outside it", () => {
    const onOpen = vi.fn();
    const onHalt = vi.fn();
    render(
      <GroupList
        label="Accounts"
        rows={[{ id: "a", title: "binance:main", second: "Trading", time: "2 h", onPress: onOpen, openLabel: "Open account", action: <button type="button" onClick={onHalt}>Halt</button> }]}
      />,
    );
    const row = screen.getByRole("button", { name: /binance:main.*Trading.*Open account/ });
    expect(within(row).queryByRole("button")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Halt" }));
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(row);
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("marks a chosen row, a row that cannot be chosen and the open one", () => {
    render(
      <GroupList
        label="Bots"
        rows={[
          { id: "a", title: "Researcher", checked: true, onPress: noop },
          { id: "b", title: "Risk", disabled: true, checked: false },
          { id: "c", title: "Open bot", current: true, onPress: noop },
        ]}
      />,
    );
    expect(screen.getByRole("button", { name: "Researcher" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Risk" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open bot" })).toHaveAttribute("aria-current", "true");
  });

  it("draws a fact as text, not a button", () => {
    render(<GroupList label="About" rows={[{ id: "h", title: "Answers with", value: "codex · reasoning medium" }]} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("list", { name: "About" })).toHaveTextContent("codex · reasoning medium");
  });
});

describe("a status dot and a monogram", () => {
  it("always has its word, drawn or read", () => {
    render(
      <>
        <Dot tone="success" label="Idle" />
        <Dot bare tone="danger" label="Failed" />
      </>,
    );
    expect(screen.getByText("Idle")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("takes the first letter, also outside the basic plane", () => {
    const { container } = render(<Monogram name=" 𝒜lpha" />);
    expect(container).toHaveTextContent("𝒜");
  });
});

describe("what floats", () => {
  it("has the filter, the search and the add button only where given", () => {
    const onChange = vi.fn();
    const onAdd = vi.fn();
    const onFilter = vi.fn();
    const { rerender } = render(<FloatingBar search={{ label: "Find a bot", value: "", onChange }} />);
    expect(screen.queryByRole("button")).toBeNull();
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a bot" }), { target: { value: "risk" } });
    expect(onChange).toHaveBeenCalledWith("risk");
    rerender(<FloatingBar filter={{ label: "Filters", onPress: onFilter }} add={{ label: "New chat", onPress: onAdd }} />);
    expect(screen.queryByRole("searchbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    expect(onFilter).toHaveBeenCalledTimes(1);
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("says the add button opens a dialog", () => {
    render(<AddButton label="New chat" onPress={noop} />);
    expect(screen.getByRole("button", { name: "New chat" })).toHaveAttribute("aria-haspopup", "dialog");
  });
});

describe("the sheet", () => {
  it("is a dialog named by its title that closes on Close, Escape and a press outside", () => {
    const onClose = vi.fn();
    const { container } = render(
      <BottomSheet title="New chat" subtitle="Pick who to talk to" onClose={onClose}>
        rows
      </BottomSheet>,
    );
    expect(screen.getByRole("dialog", { name: "New chat" })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(container.querySelector('[role="presentation"]') as Element);
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it("stays while what it asked for is on its way", () => {
    const onClose = vi.fn();
    const { container } = render(
      <BottomSheet title="New chat" onClose={onClose} dismissible={false}>
        rows
      </BottomSheet>,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(container.querySelector('[role="presentation"]') as Element);
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("has Back and Done for steps and a search for a long list", () => {
    const back = vi.fn();
    const done = vi.fn();
    render(
      <BottomSheet title="Pick" onClose={noop} back={back} done={done} search={{ label: "Search", value: "", onChange: noop }}>
        rows
      </BottomSheet>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(back).toHaveBeenCalledTimes(1);
    expect(done).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("searchbox", { name: "Search" })).toBeInTheDocument();
  });
});

describe("a line of several things", () => {
  it("puts a dot between the ones it has", () => {
    const { container } = render(<Parts items={["Idle", null, "Head", "codex"]} />);
    expect(container).toHaveTextContent("Idle · Head · codex");
  });
});

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import datagridCss from "../src/design/primitives/datagrid.module.css?raw";
import densetableCss from "../src/design/primitives/densetable.module.css?raw";
import metricstripCss from "../src/design/primitives/metricstrip.module.css?raw";
import {
  Button,
  CellButton,
  CellText,
  DataGrid,
  DataTable,
  DeviceProvider,
  Dialog,
  EmptyState,
  HintButton,
  KeyValue,
  ListToolbar,
  MarkdownTable,
  Screen,
  Select,
  Stack,
  Steps,
} from "../src/design/primitives";
import { layout } from "../src/design/tokens/tokens";
import { tokensCss } from "../src/design/tokens/css";

// The layout audit of the PC screens (design PR 51 and PR 54), held by the shared primitives: one page header with the
// way back on a line of its own, an icon-less empty state, no box that scrolls inside the page under 200 rows, 30 px
// rows and 8 px cells, the options a form, a review and a plugin's select use, and the boot note that leaves.

const noop = () => undefined;

function onApp(element: ReactElement) {
  return render(<DeviceProvider value={{ platform: "app", widthClass: "phone" }}>{element}</DeviceProvider>);
}

afterEach(cleanup);

describe("the page header", () => {
  it("puts the way back on a line of its own above the title on the PC, at the small size", () => {
    render(
      <Screen title="Run r_1" subtitle="Backtest" back={{ label: "Runs", onPress: noop }} aside={<Button label="Compare" onPress={noop} />}>
        body
      </Screen>,
    );
    const header = screen.getByRole("heading", { level: 1, name: "Run r_1" }).closest("header")!;
    const back = within(header).getByRole("button", { name: "Runs" });
    expect(back).toHaveAttribute("data-size", "sm");
    // Its own wrapper, a sibling of the titles, not the titles' neighbour inside one row element.
    expect(back.parentElement?.parentElement).toBe(header);
    expect(back.parentElement?.tagName).toBe("SPAN");
    expect(within(header).getByText("Backtest")).toBeInTheDocument();
  });

  it("keeps the app's back button at its default size", () => {
    onApp(<Screen title="Run r_1" back={{ label: "Runs", onPress: noop }}>body</Screen>);
    expect(screen.getByRole("button", { name: "Runs" })).toHaveAttribute("data-size", "md");
  });
});

describe("a form's column", () => {
  it("is no wider than layout.form (640 px) on the PC, and keeps the whole width on the app", () => {
    expect(layout.form).toBe(640);
    expect(tokensCss()).toContain("--layout-form: 640px;");
    const { container, unmount } = render(<Stack readable>field</Stack>);
    expect(container.firstElementChild).toHaveAttribute("data-readable", "true");
    unmount();
    const app = onApp(<Stack readable>field</Stack>);
    expect(app.container.firstElementChild).not.toHaveAttribute("data-readable");
    cleanup();
    const plain = render(<Stack>field</Stack>);
    expect(plain.container.firstElementChild).not.toHaveAttribute("data-readable");
  });
});

describe("KeyValue", () => {
  it("shares out the whole width with columns fit", () => {
    render(<KeyValue columns="fit" items={[{ label: "Venue", value: "Binance" }, { label: "Status", value: "On" }]} />);
    expect(screen.getByText("Venue").closest("dl")).toHaveAttribute("data-columns", "fit");
  });

  it("gives a wide value two columns", () => {
    render(
      <KeyValue
        items={[
          { label: "Fingerprint", value: "AB:CD:EF:01:23:45:67:89", mono: true, wide: true },
          { label: "Name", value: "worker-1" },
        ]}
      />,
    );
    expect(screen.getByText("Fingerprint").parentElement).toHaveAttribute("data-wide", "true");
    expect(screen.getByText("Name").parentElement).not.toHaveAttribute("data-wide");
  });
});

describe("Dialog size medium", () => {
  it("is a medium dialog whose body scrolls between the title and the buttons", () => {
    render(
      <Dialog title="Install plugin" size="medium" actions={<Button label="Install" onPress={noop} />} onClose={noop}>
        facts
      </Dialog>,
    );
    const dialog = screen.getByRole("dialog", { name: "Install plugin" });
    expect(dialog).toHaveAttribute("data-size", "medium");
    expect(within(dialog).getByRole("region", { name: "Details of Install plugin" })).toHaveTextContent("facts");
  });

  it("leaves the default dialog without a size", () => {
    render(
      <Dialog title="Confirm" actions={<Button label="OK" onPress={noop} />} onClose={noop}>
        sure?
      </Dialog>,
    );
    expect(screen.getByRole("dialog", { name: "Confirm" })).not.toHaveAttribute("data-size");
  });
});

describe("Select fit", () => {
  it("marks the field so it keeps the width of its list", () => {
    render(<Select label="Period" value="d" fit options={[{ value: "d", label: "Day" }]} onChange={noop} />);
    expect(screen.getByText("Period", { selector: "label" }).parentElement).toHaveAttribute("data-fit", "true");
  });

  it("writes an option's state chip at the end of its row", () => {
    render(
      <Select
        label="Run on"
        value="main"
        defaultOpen
        options={[
          { value: "main", label: "This computer" },
          { value: "w1", label: "worker-1", chip: { label: "Offline", tone: "danger", icon: "alert" } },
        ]}
        onChange={noop}
      />,
    );
    expect(screen.getByRole("option", { name: /worker-1/ })).toHaveTextContent("Offline");
  });
});

describe("the empty state", () => {
  it("is a sentence and its action as a button on the PC, with no picture", () => {
    const { container } = render(
      <EmptyState title="No runs yet" icon="flask" action={{ label: "New backtest", onPress: noop }}>
        A backtest you start shows here.
      </EmptyState>,
    );
    expect(container.querySelector("svg")).toBeNull();
    expect(screen.getByRole("button", { name: "New backtest" })).toBeInTheDocument();
  });

  it("keeps its picture on the app", () => {
    const { container } = onApp(<EmptyState title="No runs yet" icon="flask" />);
    expect(container.querySelector("svg")).not.toBeNull();
  });
});

describe("no box that scrolls inside the page", () => {
  it("lets a data grid grow with its rows on the PC, and boxes it on the app", () => {
    const rows = Array.from({ length: 40 }, (_, index) => [String(index)]);
    render(<DataGrid label="Bars" columns={[{ key: "a", header: "A" }]} rows={rows} visibleRows={18} />);
    expect(screen.getByRole("region", { name: "Bars" }).style.maxHeight).toBe("");
    cleanup();
    onApp(<DataGrid label="Bars" columns={[{ key: "a", header: "A" }]} rows={rows} visibleRows={18} />);
    expect(screen.getByRole("region", { name: "Bars" }).style.maxHeight).not.toBe("");
  });

  it("draws every row of a table under 200 rows, with no window of its own", () => {
    const rows = Array.from({ length: 199 }, (_, index) => ({ id: `r${index}` }));
    const { container } = render(
      <DataTable label="Runs" columns={[{ id: "id", label: "Id", priority: 1, primary: true, render: (row) => <CellText>{row.id}</CellText> }]} rows={rows} rowKey={(row) => row.id} />,
    );
    expect(container.querySelector("[data-windowed]")).toBeNull();
    expect(within(screen.getByRole("table", { name: "Runs" })).getAllByRole("row")).toHaveLength(200);
  });

  it("grows an opened table of a reply with the transcript on the PC", () => {
    const rows = Array.from({ length: 12 }, (_, index) => [[{ kind: "text" as const, text: `row ${index}` }]]);
    const { container } = render(<MarkdownTable head={["Name"]} rows={rows} numeric={[false]} cell={(spans) => spans[0]?.text} expanded label="Names" />);
    expect(container.querySelector("[data-tall]")).toBeNull();
  });
});

describe("the PC's density", () => {
  it("draws 30 px grid rows, 8 px dense cells and a metric line that never scrolls up and down", () => {
    expect(datagridCss).toMatch(/\.table:not\(\[data-touch\]\) \.cell \{\s*height: var\(--target-row\);\s*padding-block: 0;/);
    expect(densetableCss).toMatch(/\[data-platform="pc"\]\) \.cell:not\(\[data-pick\]\) \{\s*padding-inline: var\(--space-3\);/);
    expect(metricstripCss).toMatch(/\.line\[data-platform="pc"\] \{\s*overflow-y: hidden;/);
  });

  it("marks the list toolbar as the PC's, so it stays on one line", () => {
    render(<ListToolbar label="Runs" search={{ label: "Search runs", placeholder: "Search", value: "", onChange: noop }} />);
    expect(screen.getByRole("toolbar", { name: "Runs" }).parentElement).toHaveAttribute("data-platform", "pc");
  });
});

describe("the smaller options the audited screens use", () => {
  it("says a single row in the singular", () => {
    render(
      <DataTable
        label="One"
        columns={[{ id: "id", label: "Id", priority: 1, primary: true, render: (row: { id: string }) => <CellText>{row.id}</CellText> }]}
        rows={[{ id: "only" }]}
        rowKey={(row) => row.id}
        footer={{ total: 1 }}
      />,
    );
    expect(screen.getByText("1 row")).toBeInTheDocument();
  });

  it("writes a command cell untranslated with its whole text on hover, and says a cell button opens a dialog", () => {
    render(
      <>
        <CellText code>vth runs list</CellText>
        <CellButton label="Rename" popup="dialog" onPress={noop} />
      </>,
    );
    const code = screen.getByText("vth runs list");
    expect(code).toHaveAttribute("translate", "no");
    expect(code).toHaveAttribute("title", "vth runs list");
    expect(screen.getByRole("button", { name: "Rename" })).toHaveAttribute("aria-haspopup", "dialog");
  });

  it("writes a step's note and its own word", () => {
    render(<Steps label="Job" steps={[{ id: "started", label: "Started", state: "done", note: "at 09:10", word: "Now" }]} />);
    expect(screen.getByText("at 09:10")).toBeInTheDocument();
    expect(screen.getByText("Now")).toBeInTheDocument();
  });

  it("keeps an off hint button in the tab order with aria-disabled", () => {
    render(
      <HintButton lines={["The main does not answer."]} disabled label="Start" attrs={{ "data-variant": "primary" }}>
        Start
      </HintButton>,
    );
    const button = screen.getByRole("button", { name: "Start" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAttribute("data-variant", "primary");
    expect(button).not.toBeDisabled();
  });
});

describe("the boot note", () => {
  const page = new DOMParser().parseFromString(indexHtml, "text/html");
  const script = [...page.querySelectorAll("script:not([src])")].map((element) => element.textContent ?? "")[0] ?? "";

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    document.head.innerHTML = "";
    document.body.innerHTML = `<div id="root">${page.getElementById("boot")?.outerHTML ?? ""}</div>`;
  });

  afterEach(() => {
    vi.useRealTimers();
    document.documentElement.removeAttribute("data-theme");
  });

  it("leaves with the placeholder when the app arrives after the slow note", async () => {
    new Function(script)();
    vi.advanceTimersByTime(15000);
    expect(document.getElementById("boot-note")?.getAttribute("role")).toBe("status");
    await act(async () => {
      document.getElementById("root")!.innerHTML = "<main>the app</main>";
      await Promise.resolve();
    });
    expect(document.getElementById("boot-note")).toBeNull();
  });

  it("stays while the placeholder is still there", async () => {
    new Function(script)();
    vi.advanceTimersByTime(15000);
    await act(async () => {
      document.getElementById("root")!.append(document.createElement("span"));
      await Promise.resolve();
    });
    expect(document.getElementById("boot-note")?.textContent).toContain("Still loading");
  });

  it("is not taken away when it says the app did not load", async () => {
    new Function(script)();
    vi.advanceTimersByTime(15000);
    const failure = document.getElementById("boot-note")!;
    failure.setAttribute("role", "alert");
    await act(async () => {
      document.getElementById("root")!.innerHTML = "<main>the app</main>";
      await Promise.resolve();
    });
    expect(document.getElementById("boot-note")).toBe(failure);
  });
});

it("fires a press of the empty state's action", () => {
  const onPress = vi.fn();
  render(<EmptyState title="No orders" action={{ label: "New order", onPress }} />);
  fireEvent.click(screen.getByRole("button", { name: "New order" }));
  expect(onPress).toHaveBeenCalledOnce();
});

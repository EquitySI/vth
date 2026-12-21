import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState, type ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../index.html?raw";
import controlsCss from "../src/design/primitives/controls.module.css?raw";
import dataCss from "../src/design/primitives/data.module.css?raw";
import datagridCss from "../src/design/primitives/datagrid.module.css?raw";
import densetableCss from "../src/design/primitives/densetable.module.css?raw";
import feedbackCss from "../src/design/primitives/feedback.module.css?raw";
import layoutCss from "../src/design/primitives/layout.module.css?raw";
import metricstripCss from "../src/design/primitives/metricstrip.module.css?raw";
import popoverCss from "../src/design/primitives/popover.module.css?raw";
import sqleditorCss from "../src/design/primitives/sqleditor.module.css?raw";
import stepsCss from "../src/design/primitives/steps.module.css?raw";
import textCss from "../src/design/primitives/text.module.css?raw";
import {
  Badge,
  Button,
  CellButton,
  CellText,
  Checkbox,
  CopyCode,
  DataGrid,
  DataTable,
  DeviceProvider,
  Dialog,
  EmptyState,
  Grid,
  HintButton,
  KeyValue,
  ListToolbar,
  MainLinkProvider,
  MarkdownTable,
  Menu,
  Popover,
  RowSwitch,
  Screen,
  SecretField,
  Segmented,
  Select,
  Stack,
  Steps,
  Table,
  Text,
  TextField,
} from "../src/design/primitives";
import { vi as catalog } from "../src/i18n/vi";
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

// The shared base at the design's commit (FINAL-19): one test per gap row, named by its id, that fails if the element goes.

/** The declarations of one rule of a sheet, or "" when the sheet has no such rule. */
function rule(sheet: string, selector: string): string {
  const at = sheet.indexOf(`${selector} {`);
  return at < 0 ? "" : sheet.slice(at, sheet.indexOf("}", at));
}

const OFFLINE = "The main does not answer.";

describe("the shared base at the design's commit", () => {
  it("SB-01: blocks a write while the main does not answer, as it blocks primary and danger", () => {
    render(
      <MainLinkProvider why={OFFLINE}>
        <Button label="Save" variant="secondary" kind="write" onPress={noop} />
        <Button label="Read again" variant="secondary" onPress={noop} />
        <Button label="Save anyway" variant="secondary" kind="write" needsMain={false} onPress={noop} />
      </MainLinkProvider>,
    );
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toHaveAttribute("data-blocked", "true");
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Read again" })).not.toHaveAttribute("data-blocked");
    expect(screen.getByRole("button", { name: "Save anyway" })).not.toHaveAttribute("data-blocked");
  });

  it("SB-02: draws a blocked button as an off primary one at the control height, still focusable", () => {
    const blocked = rule(controlsCss, ".button[data-blocked]");
    expect(blocked).toContain("background: var(--color-bg-hover)");
    expect(blocked).toContain("cursor: not-allowed");
    expect(blocked).toContain("min-height: var(--target-control)");
    expect(rule(controlsCss, ".button[data-blocked][data-size=\"sm\"]")).toContain("min-height: var(--target-min)");
    // A pointer over it changes nothing.
    expect(controlsCss).toContain(".button:hover:not(:disabled):not([data-blocked])");
  });

  it("SB-03: gives a compact field of a number 88 px (xs) or 128 px (sm)", () => {
    render(
      <>
        <TextField label="Trials" value="40" onChange={noop} compact width="xs" />
        <TextField label="Seed" value="7" onChange={noop} compact width="sm" />
        <TextField label="Name" value="a" onChange={noop} width="xs" />
      </>,
    );
    const field = (name: string) => screen.getByRole("textbox", { name }).closest("[class*='field']");
    expect(field("Trials")).toHaveAttribute("data-width", "xs");
    expect(field("Seed")).toHaveAttribute("data-width", "sm");
    // Only a compact field takes a width of its text.
    expect(field("Name")).not.toHaveAttribute("data-width");
    expect(rule(controlsCss, ".field[data-compact][data-width=\"xs\"]")).toContain("width: 88px");
    expect(rule(controlsCss, ".field[data-compact][data-width=\"sm\"]")).toContain("width: 128px");
  });

  it("SB-04: grows a bare checkbox's press area to 24 px with a label of its own", () => {
    const onChange = vi.fn();
    const { container } = render(<Checkbox label="Pick ema_cross" checked={false} onChange={onChange} hideLabel />);
    const box = screen.getByRole("checkbox", { name: "Pick ema_cross" });
    expect(box.parentElement).toHaveAttribute("data-pad", "true");
    const pad = container.querySelector<HTMLLabelElement>(`label[for="${box.id}"]`);
    expect(pad).toHaveAttribute("aria-hidden", "true");
    // The name is the box's alone, and the box lies above the label round it.
    expect(pad).toHaveTextContent("");
    expect(rule(controlsCss, ".toggle[data-pad] .checkbox")).toContain("z-index: var(--z-raised)");
    fireEvent.click(pad!);
    expect(onChange).toHaveBeenCalledWith(true);
    expect(rule(controlsCss, ".padLabel")).toContain("inset: calc((var(--target-min) - var(--space-5)) / -2)");
  });

  it("SB-05: starts the focus on the first button when asked, on the dialog otherwise", () => {
    const actions = (
      <>
        <Button label="Cancel" variant="secondary" onPress={noop} />
        <Button label="Revoke" variant="danger" onPress={noop} />
      </>
    );
    const first = render(
      <Dialog title="Revoke the key" actions={actions} onClose={noop} focusFirstAction>
        sure?
      </Dialog>,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    first.unmount();
    render(
      <Dialog title="Revoke the key" actions={actions} onClose={noop}>
        sure?
      </Dialog>,
    );
    expect(screen.getByRole("dialog", { name: "Revoke the key" })).toHaveFocus();
  });

  it("SB-06: draws a badge in the accent tone, keeps somebody's own label untranslated and cuts a long one", () => {
    render(
      <>
        <Badge label="momentum" tone="accent" verbatim />
        <Badge label="a very long tag of a plugin that does not fit" fit />
      </>,
    );
    const tag = screen.getByText("momentum");
    expect(tag).toHaveAttribute("translate", "no");
    expect(tag.parentElement).toHaveAttribute("data-tone", "accent");
    const long = screen.getByText("a very long tag of a plugin that does not fit").parentElement;
    expect(long).toHaveAttribute("data-fit", "true");
    expect(long).toHaveAttribute("title", "a very long tag of a plugin that does not fit");
    expect(rule(feedbackCss, ".badge[data-tone=\"accent\"]")).toContain("color: var(--color-text-link)");
    expect(rule(feedbackCss, ".badge[data-fit] > span:last-child")).toContain("text-overflow: ellipsis");
  });

  it("SB-07: writes text in the accent tone, and somebody's own text untranslated", () => {
    render(
      <>
        <Text tone="accent">Main</Text>
        <Text verbatim>worker-1</Text>
      </>,
    );
    expect(screen.getByText("Main")).toHaveAttribute("data-tone", "accent");
    expect(screen.getByText("worker-1")).toHaveAttribute("translate", "no");
    expect(rule(textCss, ".text[data-tone=\"accent\"]")).toContain("color: var(--color-text-link)");
  });

  it("SB-08: names a menu's trigger with what it shows (label in name)", () => {
    const groups = [{ id: "g", items: [{ id: "a", label: "A" }] }];
    render(
      <>
        <Menu label="Rows per page" text="20 per page" groups={groups} onPick={noop} />
        <Menu label="Sort" text="Sort: Name, A to Z" groups={groups} onPick={noop} />
        <Menu label="Halt an account" text="Halt" groups={groups} onPick={noop} />
      </>,
    );
    expect(screen.getByRole("button", { name: "20 per page, Rows per page" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sort: Name, A to Z" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Halt an account" })).toBeInTheDocument();
    expect(catalog["{n} per page, Rows per page"]).toBeDefined();
  });

  it("SB-09: closes a popover on Tab past its last control or Shift+Tab before its first, and gives the focus back", () => {
    function Jobs() {
      const [open, setOpen] = useState(false);
      return (
        <Popover label="Jobs" icon="clock" text="Jobs" title="Jobs" open={open} onOpenChange={setOpen}>
          <button type="button">Open all jobs</button>
        </Popover>
      );
    }
    render(<Jobs />);
    const trigger = screen.getByRole("button", { name: "Jobs" });
    fireEvent.click(trigger);
    const last = screen.getByRole("button", { name: "Open all jobs" });
    last.focus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(screen.queryByRole("dialog", { name: "Jobs" })).toBeNull();
    expect(trigger).toHaveFocus();
    fireEvent.click(trigger);
    const first = screen.getByRole("button", { name: "Close Jobs" });
    first.focus();
    fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    expect(screen.queryByRole("dialog", { name: "Jobs" })).toBeNull();
    expect(trigger).toHaveFocus();
    // Escape is the layer's, as for every popup: it still closes it and gives the focus back.
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getByRole("button", { name: "Open all jobs" }), { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Jobs" })).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("SB-10: draws steps in one column, a stack that grows and a grid of so many columns", () => {
    render(
      <>
        <Steps label="Install" single steps={[{ id: "a", label: "Fetch", state: "done" }]} />
        <Stack grow>grows</Stack>
        <Grid columns={3}>cells</Grid>
      </>,
    );
    expect(screen.getByRole("list", { name: "Install" })).toHaveAttribute("data-single", "true");
    expect(screen.getByText("grows")).toHaveAttribute("data-grow", "true");
    expect(screen.getByText("cells").style.gridTemplateColumns).toMatch(/^repeat\(3, minmax\(0(px)?, 1fr\)\)$/);
    expect(rule(stepsCss, ".steps[data-single]")).toContain("grid-template-columns: minmax(0, 1fr)");
    expect(rule(layoutCss, ".stack[data-grow]")).toContain("flex: 1 1 0");
  });

  it("SB-11: puts a table's columns at fixed shares and opens a row on a press, not on a control in it", () => {
    const onRowPress = vi.fn();
    const rows = [{ id: "r1", name: "ema_cross" }];
    render(
      <Table
        label="Plugins"
        rows={rows}
        rowKey={(row) => row.id}
        onRowPress={onRowPress}
        columns={[
          { key: "name", header: "Name", primary: true, share: 60, cell: (row) => row.name },
          { key: "act", header: "Action", cell: () => <button type="button">Remove</button> },
        ]}
      />,
    );
    const table = screen.getByRole("table", { name: "Plugins" });
    expect(table).toHaveAttribute("data-fixed", "true");
    expect(within(table).getByRole("columnheader", { name: "Name" })).toHaveStyle({ width: "60%" });
    fireEvent.click(within(table).getByRole("button", { name: "Remove" }));
    expect(onRowPress).not.toHaveBeenCalled();
    fireEvent.click(within(table).getByText("ema_cross"));
    expect(onRowPress).toHaveBeenCalledWith(rows[0]);
    expect(rule(dataCss, ".table[data-fixed]")).toContain("table-layout: fixed");
  });

  it("SB-12: keeps a row switch out of the tab order in a grid row, and draws its change on the way", () => {
    render(
      <>
        <RowSwitch label="Enable nightly" checked onChange={noop} tab={-1} />
        <RowSwitch label="Enable hourly" checked={false} onChange={noop} busy />
      </>,
    );
    expect(screen.getByRole("switch", { name: "Enable nightly" })).toHaveAttribute("tabindex", "-1");
    const hourly = screen.getByRole("switch", { name: "Enable hourly" });
    expect(hourly).toHaveAttribute("aria-busy", "true");
    expect(hourly.querySelector("[class*='spinner']")).not.toBeNull();
  });

  it("SB-13: shows a secret when the eye is pressed, and hides it again", () => {
    render(<SecretField label="API secret" value="s3cr3t" onChange={noop} />);
    const field = screen.getByLabelText("API secret");
    expect(field).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show the secret" }));
    expect(field).toHaveAttribute("type", "text");
    const hide = screen.getByRole("button", { name: "Hide the secret" });
    expect(hide).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(hide);
    expect(field).toHaveAttribute("type", "password");
    expect(catalog["Show the secret"]).toBeDefined();
    expect(catalog["Hide the secret"]).toBeDefined();
  });

  it("SB-14: names the copy button by its own words when it has them", () => {
    render(
      <>
        <CopyCode label="Skill prompt" value="Use the skill" onCopy={noop} copyLabel="Copy prompt" />
        <CopyCode label="Install command" value="vth install" onCopy={noop} />
      </>,
    );
    expect(screen.getByRole("button", { name: "Copy prompt" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy Install command" })).toBeInTheDocument();
  });

  it("SB-15: draws the focus of a data grid's cell and of the SQL editor with the focus tokens", () => {
    expect(datagridCss).toContain("outline-offset: var(--focus-inset)");
    expect(sqleditorCss).toContain("outline: var(--focus-ring)");
    expect(tokensCss()).toMatch(/--focus-inset:/);
    expect(tokensCss()).toMatch(/--focus-ring:/);
  });

  it("SH-04: makes a popover 380 px wide (popover width), not the dock's width", () => {
    expect(layout.popoverWidth).toBe(380);
    expect(tokensCss()).toContain("--layout-popover-width: 380px;");
    expect(rule(popoverCss, ".popup")).toContain("width: var(--layout-popover-width)");
  });

  it("SH-27: makes a segmented bar 28 px high with options of the 24 px target", () => {
    render(<Segmented label="Span" value="1D" options={[{ value: "1D", label: "1D" }, { value: "1W", label: "1W" }]} onChange={noop} busy />);
    const bar = screen.getByRole("radiogroup", { name: "Span" });
    expect(bar).toHaveAttribute("aria-busy", "true");
    expect(rule(controlsCss, ".segmented")).toContain("min-height: var(--target-control)");
    expect(rule(controlsCss, ".segment")).toContain("min-height: var(--target-min)");
    expect(tokensCss()).toContain("--target-control: 28px;");
    expect(tokensCss()).toContain("--target-min: 24px;");
  });
});

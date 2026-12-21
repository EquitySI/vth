import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as kit from "../src/design/primitives";
import { COPIED } from "./design-copied";
import {
  Adaptive,
  ActionBar,
  AddButton,
  AlertBell,
  AppPage,
  BotAvatar,
  BottomSheet,
  ContextChip,
  CopyButton,
  DaySeparator,
  DeviceProvider,
  Disclosure,
  DockCard,
  Dot,
  Facts,
  GroupCard,
  GroupList,
  HintButton,
  Inline,
  Monogram,
  PaneProvider,
  Parts,
  Popover,
  PopoverList,
  PopoverNote,
  PopoverRow,
  ReplyMessage,
  Screen,
  SectionLinks,
  Section,
  SplitPanel,
  UserMessage,
  WideButton, WindowFrame,
  Badge,
  BareField,
  BlockTable,
  Button,
  Card,
  Checkbox,
  ChoiceGroups,
  Code,
  CodeDisplay,
  CodeView,
  Columns,
  CopyCode,
  CoverageBar,
  DataGrid,
  DenseTable,
  Dialog,
  DiffTable,
  Divider,
  EmptyState,
  FactList,
  FactSection,
  FeedList,
  FilterChips,
  Grid,
  Heading,
  HeatGrid,
  Icon,
  Kbd,
  KeyValue,
  LineChart,
  LineSwatch,
  Mark,
  Menu,
  Meter,
  MetricStrip,
  Notice,
  Palette,
  Panes,
  PriceChart,
  ProgressBar,
  RichText,
  RowList,
  RowSwitch,
  RunStrip,
  RunTimeline,
  ScrollTable,
  SearchField,
  Segmented,
  SecretField,
  Select,
  SettingList,
  SettingRow,
  SettingSection,
  Sheet,
  Skeleton,
  Spacer,
  Sparkline,
  Spinner,
  SqlEditor,
  Stack,
  Stat,
  StatBar,
  StateDot,
  StepLine,
  Steps,
  Switch,
  Table,
  Tabs,
  Text,
  TextArea,
  TextField,
  TimeAgo,
  ToastStack,
  Toolbar,
  ToolbarSearch,
  UpdatingMark,
} from "../src/design/primitives";
import { tokensCss } from "../src/design/tokens/css";
import { themes } from "../src/design/tokens/tokens";
import { ApiError } from "../src/design/contract/common";
import { useResource } from "../src/screens/shared/resource";
import { LoadingShape } from "../src/design/primitives/loading";

const noop = (): undefined => undefined;
const THEMES = ["light", "dark"] as const;

const series = [{ id: "a", label: "Equity", color: "s1" as const, points: [{ t: 1, v: 1 }, { t: 2, v: 2 }, { t: 3, v: 1.5 }] }];
const bars = [
  { t: 1, open: 1, high: 2, low: 0.5, close: 1.5, volume: 10 },
  { t: 2, open: 1.5, high: 2.5, low: 1, close: 2, volume: 12 },
];

// One element per control, with the smallest props that draw it. A control that needs the shell around it
// (the workspace, the sidebar, the app shell, the chat and the phone parts) is in PARTS below.
const CONTROLS: Record<string, () => ReactElement> = {
  ActionBar: () => (
    <ActionBar label="Actions">
      <Button label="Save" onPress={noop} />
    </ActionBar>
  ),
  AddButton: () => <AddButton label="Add" onPress={noop} />,
  AlertBell: () => <AlertBell unread={2} worst="warning" onPress={noop} />,
  AppPage: () => <AppPage>page</AppPage>,
  BotAvatar: () => <BotAvatar name="Ada" />,
  BottomSheet: () => (
    <BottomSheet title="Sheet" onClose={noop}>
      body
    </BottomSheet>
  ),
  ContextChip: () => <ContextChip address="/research/runs" onRemove={noop} />,
  CopyButton: () => <CopyButton text="x" />,
  DaySeparator: () => <DaySeparator label="Today" />,
  DeviceProvider: () => (
    <DeviceProvider value={{ platform: "app", widthClass: "phone" }}>
      <Button label="Save" onPress={noop} />
    </DeviceProvider>
  ),
  Disclosure: () => <Disclosure label="More">hidden</Disclosure>,
  DockCard: () => <DockCard label="Card">text</DockCard>,
  Dot: () => <Dot tone="success" label="Ready" />,
  Facts: () => <Facts groups={[{ title: "Group", rows: [{ label: "Name", value: "x" }] }]} />,
  GroupCard: () => <GroupCard>text</GroupCard>,
  GroupList: () => <GroupList label="List" rows={[{ id: "a", title: "One" }]} />,
  HintButton: () => <HintButton lines={["one"]} label="Why" />,
  Inline: () => <Inline>text</Inline>,
  Monogram: () => <Monogram name="Ada" />,
  PaneProvider: () => (
    <PaneProvider focused>
      <span>pane</span>
    </PaneProvider>
  ),
  Parts: () => <Parts items={["a", "b"]} />,
  Popover: () => (
    <Popover label="Jobs" icon="info" text="1 running" title="Jobs" open onOpenChange={noop}>
      <PopoverList label="Rows">
        <PopoverRow title="Download" state={{ word: "Running", tone: "info" }} detail="40 %" />
      </PopoverList>
      <PopoverNote>note</PopoverNote>
    </Popover>
  ),
  ReplyMessage: () => <ReplyMessage label="Reply">text</ReplyMessage>,
  Screen: () => <Screen title="Runs">text</Screen>,
  SectionLinks: () => <SectionLinks label="Sections" items={[{ id: "a", label: "A" }]} current="a" onPick={noop} />,
  Section: () => <Section label="Recent">text</Section>,
  SplitPanel: () => <SplitPanel main={<span>main</span>} side={<span>side</span>} />,
  UserMessage: () => <UserMessage label="You">hello</UserMessage>,
  WideButton: () => <WideButton label="Add" icon="plus" onPress={noop} />,
  WindowFrame: () => <WindowFrame width={400}>text</WindowFrame>,
  Adaptive: () => <Adaptive pc={<span>pc</span>} app={<span>app</span>} />,
  Badge: () => <Badge label="Ready" tone="success" />,
  BareField: () => <BareField>text</BareField>,
  BlockTable: () => <BlockTable label="Blocks" columns={[{ title: "Train" }, { title: "Test" }]} rows={[{ label: "Sharpe", values: ["1.2", "0.9"] }]} />,
  Button: () => <Button label="Save" onPress={noop} />,
  Card: () => <Card title="Card">text</Card>,
  Checkbox: () => <Checkbox label="Agree" checked onChange={noop} />,
  ChoiceGroups: () => <ChoiceGroups label="Venue" groups={[{ label: "Spot", options: [{ value: "a", label: "A" }] }]} value="a" onChange={noop} />,
  Code: () => <Code label="Command">vth runs list</Code>,
  CodeDisplay: () => <CodeDisplay label="Code" value="print(1)" />,
  CodeView: () => <CodeView label="Source" code={"a = 1\nb = 2"} />,
  Columns: () => <Columns main={<span>main</span>} side={<span>side</span>} />,
  CopyCode: () => <CopyCode label="Address" value="vth data list" onCopy={noop} />,
  CoverageBar: () => <CoverageBar label="Coverage" from={0.1} to={0.9} />,
  DataGrid: () => <DataGrid label="Grid" columns={[{ key: "a", header: "A" }]} rows={[["1"]]} />,
  DenseTable: () => <DenseTable label="Rows" columns={[{ key: "a", header: "A", cell: (row: { id: string }) => row.id }]} rows={[{ id: "r1" }]} rowKey={(row) => row.id} />,
  Dialog: () => (
    <Dialog title="Confirm" actions={<Button label="OK" onPress={noop} />} onClose={noop}>
      Are you sure?
    </Dialog>
  ),
  DiffTable: () => <DiffTable label="Compare" columns={["r1", "r2"]} rows={[{ label: "Sharpe", values: ["1", "2"], differs: true }]} />,
  Divider: () => <Divider />,
  EmptyState: () => <EmptyState title="Nothing here" />,
  FactList: () => <FactList items={[{ label: "Name", value: "mom_20" }]} />,
  FactSection: () => <FactSection title="Facts">text</FactSection>,
  FeedList: () => <FeedList label="Alerts" items={[{ id: "1", icon: "info", title: "Title", text: "Text" }]} />,
  FilterChips: () => <FilterChips label="Filters" chips={[{ id: "a", label: "Spot" }]} onRemove={noop} onClear={noop} />,
  Grid: () => (
    <Grid min={120}>
      <span>a</span>
    </Grid>
  ),
  Heading: () => <Heading level={2}>Title</Heading>,
  HeatGrid: () => <HeatGrid label="Correlation" names={["a", "b"]} values={[[1, 0.5], [0.5, 1]]} format={(value) => value.toFixed(2)} />,
  Icon: () => <Icon name="info" />,
  Kbd: () => <Kbd keys={["Ctrl", "K"]} />,
  KeyValue: () => <KeyValue items={[{ label: "Name", value: "x" }]} />,
  LineChart: () => <LineChart label="Equity" series={series} yFormat={String} xFormat={String} />,
  LineSwatch: () => <LineSwatch color="s1" dash="dash" />,
  Mark: () => <Mark text="a b" />,
  Menu: () => <Menu label="System" groups={[{ id: "g", items: [{ id: "x", label: "Settings" }] }]} onPick={noop} text="Menu" />,
  Meter: () => <Meter label="Memory" value={1} max={4} text="1 of 4 GB" />,
  MetricStrip: () => <MetricStrip label="Metrics" items={[{ label: "Return", value: "+1.2 %" }]} />,
  Notice: () => <Notice title="Heads up">text</Notice>,
  Palette: () => (
    <Palette
      label="Command palette"
      query=""
      onQuery={noop}
      groups={[{ id: "g", label: "Go to", options: [{ id: "a", label: "Runs" }] }]}
      selected="a"
      onSelect={noop}
      onRun={noop}
      onMove={noop}
      onRunSelected={noop}
      onClose={noop}
      empty="Nothing"
      hints={[{ keys: ["Esc"], label: "Close" }]}
    />
  ),
  Panes: () => <Panes main={<span>main</span>} side={<span>side</span>} sideLabel="Details" placement="side" />,
  PriceChart: () => <PriceChart label="Price" name="BTC" bars={bars} priceFormat={String} volumeFormat={String} axisFormat={String} xFormat={String} />,
  ProgressBar: () => <ProgressBar label="Download" value={0.4} />,
  RichText: () => <RichText text="Run `vth runs list` now" />,
  RowList: () => <RowList label="Rows" items={[{ id: "a", primary: "One" }]} />,
  RowSwitch: () => <RowSwitch label="Enabled" checked onChange={noop} />,
  RunStrip: () => <RunStrip runs={[{ id: "a", state: "ok", label: "Run a" }]} />,
  RunTimeline: () => <RunTimeline label="Runs" rows={[{ id: "a", name: "Daily", marks: [{ id: "m", at: 1, state: "ok", label: "Run" }] }]} ticks={[{ at: 0, label: "0" }]} now={2} />,
  ScrollTable: () => <ScrollTable label="Rows" head={["A", "B"]} rows={[["1", "2"]]} />,
  SearchField: () => <SearchField label="Search" value="" onChange={noop} />,
  Segmented: () => <Segmented label="View" value="a" options={[{ value: "a", label: "A" }, { value: "b", label: "B" }]} onChange={noop} />,
  SecretField: () => <SecretField label="Key" value="" onChange={noop} />,
  Select: () => <Select label="Profile" value="a" options={[{ value: "a", label: "A" }]} onChange={noop} />,
  SettingList: () => (
    <SettingList>
      <SettingRow label="Theme">value</SettingRow>
    </SettingList>
  ),
  SettingSection: () => (
    <SettingSection id="s" title="Section">
      <SettingRow label="Theme">value</SettingRow>
    </SettingSection>
  ),
  Sheet: () => <Sheet label="Detail">text</Sheet>,
  Skeleton: () => <Skeleton label="Loading the runs" />,
  Spacer: () => <Spacer />,
  Sparkline: () => <Sparkline label="Trend" values={[1, 2, 3]} format={String} />,
  Spinner: () => <Spinner label="Working" />,
  SqlEditor: () => <SqlEditor label="Query" value="select 1" onChange={noop} onRun={noop} />,
  Stack: () => (
    <Stack>
      <span>a</span>
    </Stack>
  ),
  Stat: () => <Stat label="Return" value="+1.2 %" />,
  StatBar: () => <StatBar label="Figures" items={[{ label: "Accounts", value: "2" }]} />,
  StateDot: () => <StateDot label="Ready" />,
  StepLine: () => <StepLine label="Steps" steps={[{ id: "a", label: "A", note: "n", state: "done" }]} current="a" onPick={noop} />,
  Steps: () => <Steps label="Checks" steps={[{ id: "a", label: "A", state: "done" }]} />,
  Switch: () => <Switch label="Enabled" checked onChange={noop} />,
  Table: () => <Table label="Runs" columns={[{ key: "a", header: "A", cell: (row: { id: string }) => row.id }]} rows={[{ id: "r1" }]} rowKey={(row) => row.id} />,
  Tabs: () => (
    <Tabs label="Views" tabs={[{ id: "a", label: "A" }]} active="a" onSelect={noop}>
      content
    </Tabs>
  ),
  Text: () => <Text>text</Text>,
  TextArea: () => <TextArea label="Notes" value="" onChange={noop} />,
  TextField: () => <TextField label="Name" value="" onChange={noop} />,
  TimeAgo: () => <TimeAgo iso="2026-12-10T00:00:00Z" text="1 h ago" exact="10 Dec" />,
  ToastStack: () => (
    <ToastStack label="Toasts" toasts={[{ id: "1", tone: "info", icon: "info", title: "T", text: "x", actionLabel: "Open", onAction: noop, onDismiss: noop }]} />
  ),
  Toolbar: () => <Toolbar label="Tools" start={<span>a</span>} />,
  ToolbarSearch: () => <ToolbarSearch label="Search" value="" onChange={noop} />,
  UpdatingMark: () => <UpdatingMark />,
};

// Parts that need the workspace, the sidebar, the app shell or the chat around them: the packages that take the shell
// and the chat over draw them inside it (the popover's rows are drawn inside Popover above). Every other export is a
// control drawn here.
const PARTS = new Set([
  "AppShell", "BarCopy", "BarGroup", "BarGroupText", "BarLink", "BarNote", "BarToggle", "ChatLayout", "ChoiceSheet", "Composer",
  "DockFrame", "FloatingBar", "ListDetail", "MainChip", "MainLinkProvider", "MainOnlyNote", "PopoverList", "PopoverNote", "PopoverRow", "ReplyBar", "RunLegend", "SideBySide",
  "Sidebar", "SidebarAgent", "SidebarAgents", "SidebarBlock", "SidebarLink", "SidebarMore", "SidebarNote",
  "SidebarPlugins", "TopBar", "Workspace",
]);

// Drawn inside the control of the same row above.
const INSIDE = new Set(["SettingRow"]);

const exported = Object.entries(kit)
  .filter(([name, value]) => /^[A-Z][a-z]/.test(name) && (typeof value === "function" || (typeof value === "object" && value !== null)))
  .map(([name]) => name)
  .filter((name) => name !== "LANGUAGES" && name !== "LINE_DASHES")
  .sort();

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  document.documentElement.removeAttribute("data-theme");
});

describe("the controls of the design", () => {
  it("name every export of the kit: a control is drawn here or is a part of the shell", () => {
    const named = new Set([...Object.keys(CONTROLS), ...PARTS, ...INSIDE, ...COPIED]);
    expect(exported.filter((name) => !named.has(name))).toEqual([]);
    expect(Object.keys(CONTROLS).filter((name) => !exported.includes(name))).toEqual([]);
    expect(Object.keys(CONTROLS).length).toBeGreaterThanOrEqual(60);
  });

  it("have two themes whose colours differ", () => {
    expect(themes.light.bg.canvas).not.toBe(themes.dark.bg.canvas);
    expect(themes.light.text.default).not.toBe(themes.dark.text.default);
  });

  describe.each(THEMES)("in the %s theme", (theme) => {
    it.each(Object.keys(CONTROLS))("%s renders", (name) => {
      document.documentElement.setAttribute("data-theme", theme);
      const make = CONTROLS[name];
      expect(make, name).toBeDefined();
      const { container } = render(make?.() as ReactElement);
      expect(document.documentElement.getAttribute("data-theme")).toBe(theme);
      const drawn = container.firstElementChild ?? document.body.querySelector("[role='dialog'], [role='status'], [role='listbox']");
      expect(drawn, name).not.toBeNull();
    });
  });
});

describe("the loading parts", () => {
  const SHAPES: LoadingShape[] = ["rows", "table", "grouped", "figures", "cards", "detail", "chart", "text", "code", "chat"];

  it.each(THEMES)("draw all ten shapes in the %s theme, each with its name", (theme) => {
    document.documentElement.setAttribute("data-theme", theme);
    render(
      <>
        {SHAPES.map((shape) => (
          <Skeleton key={shape} label={`Loading ${shape}`} shape={shape} />
        ))}
      </>,
    );
    for (const shape of SHAPES) {
      expect(screen.getByLabelText(`Loading ${shape}`)).toBeInTheDocument();
    }
    expect(screen.getAllByRole("status")).toHaveLength(SHAPES.length);
  });

  it("say Loading once for the first part of a load, politely", () => {
    render(
      <>
        <Skeleton label="Loading the metrics" shape="figures" />
        <Skeleton label="Loading the chart" shape="chart" />
      </>,
    );
    expect(screen.getAllByText("Loading")).toHaveLength(1);
    expect(screen.getAllByRole("status").map((part) => part.getAttribute("aria-live"))).toEqual(["polite", "off"]);
  });

  it("add Still working after a long wait, and a FigureBar stands where a number will be", () => {
    const { container } = render(
      <>
        <Skeleton label="Loading the runs" slow />
        <Stat label="Accounts" value="" loading />
      </>,
    );
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    expect(screen.getByText("Accounts")).toBeInTheDocument();
    expect(container.querySelector("[class*='figureBar']")).not.toBeNull();
  });

  it("stop their moving light, and the spinners, under reduced motion", () => {
    const sheets = ["loading", "updatingmark", "controls", "rowswitch", "steps", "spinner"].map((name) =>
      readFileSync(join(__dirname, "../src/design/primitives", `${name}.module.css`), "utf8"),
    );
    const [loading, updating, controls, rowswitch, steps, spinner] = sheets as [string, string, string, string, string, string];
    const reduced = (css: string) => css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reduced(loading)).toMatch(/\.bar\s*\{[^}]*animation:\s*none/);
    expect(reduced(loading)).toMatch(/\.spinner\s*\{[^}]*animation:\s*none/);
    expect(reduced(controls)).toMatch(/animation:\s*none/);
    expect(reduced(updating)).toMatch(/animation:\s*none/);
    // The row switch and a running step draw the shared spinner, which stops turning by itself; they turn nothing of their own.
    expect(reduced(spinner)).toMatch(/\.ring\s*\{[^}]*animation:\s*none/);
    expect(rowswitch).not.toMatch(/animation:/);
    expect(steps).not.toMatch(/animation:/);
  });
});

describe("the updating mark", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows from 250 ms on and not before, and goes when the read ends", async () => {
    const { startUpdating } = await import("../src/design/primitives/updating");
    render(<UpdatingMark />);
    let end: () => void = noop;
    act(() => {
      end = startUpdating();
    });
    act(() => {
      vi.advanceTimersByTime(249);
    });
    expect(screen.queryByText("Updating")).toBeNull();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByText("Updating")).toBeInTheDocument();
    act(() => end());
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("shows nothing for a read that ends before 250 ms", async () => {
    const { startUpdating } = await import("../src/design/primitives/updating");
    render(<UpdatingMark />);
    let end: () => void = noop;
    act(() => {
      end = startUpdating();
    });
    act(() => {
      vi.advanceTimersByTime(100);
    });
    act(() => end());
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

describe("a busy Button", () => {
  const pending = () => {
    let finish: () => void = noop;
    const promise = new Promise<void>((resolve) => {
      finish = () => resolve();
    });
    return { promise, finish };
  };

  it("keeps its width and ignores a second press until its promise settles", async () => {
    const width = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ width: 120 } as DOMRect);
    const { promise, finish } = pending();
    const press = vi.fn(() => promise);
    render(<Button label="Update" onPress={press} />);
    const button = screen.getByRole("button", { name: "Update" });
    fireEvent.click(button);
    expect(button).toHaveStyle({ minWidth: "120px" });
    expect(button).toHaveAttribute("aria-busy", "true");
    fireEvent.click(button);
    fireEvent.click(button);
    expect(press).toHaveBeenCalledTimes(1);
    await act(async () => finish());
    expect(button).not.toHaveAttribute("aria-busy");
    expect(button).not.toHaveStyle({ minWidth: "120px" });
    fireEvent.click(button);
    expect(press).toHaveBeenCalledTimes(2);
    width.mockRestore();
  });

  it("takes no press with the busy prop and keeps its icon's place for the spinner", () => {
    const press = vi.fn();
    render(<Button label="Save" icon="info" busy onPress={press} />);
    const button = screen.getByRole("button", { name: "Save" });
    fireEvent.click(button);
    expect(press).not.toHaveBeenCalled();
    expect(button.querySelectorAll("svg")).toHaveLength(0);
    expect(button.querySelector("[aria-hidden='true']")).not.toBeNull();
  });
});

// ---- no colour literal outside the tokens

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.(ts|tsx|css)$/.test(entry) && !/\.test\.tsx?$/.test(entry) ? [path] : [];
  });
}

describe("the tokens in the stylesheet", () => {
  it("are tokensCss() as it is, and leave the values of the app's own variables where they were", () => {
    const sheet = readFileSync(join(__dirname, "../src/styles.css"), "utf8");
    const block = sheet.slice(sheet.indexOf("/* tokens:start */") + "/* tokens:start */".length + 1, sheet.indexOf("/* tokens:end */"));
    expect(block).toBe(tokensCss());
    // The block comes first: the colour scheme and the variables written after it keep their values.
    expect(sheet.indexOf("/* tokens:end */")).toBeLessThan(sheet.indexOf(":root {\n  --bg: #0b0e13;"));
    expect(sheet).toContain("--bg: #0b0e13; --panel: #11151c;");
  });
});

describe("colours", () => {
  const root = join(__dirname, "../src");
  const COLOUR = /#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|oklch|oklab|lab|lch|hwb)\(/;

  it("are written only in web/src/design/tokens/ (and the stylesheet that mirrors them)", () => {
    const files = [join(root, "design"), join(root, "i18n"), join(root, "screens"), join(root, "routes")].flatMap(sources);
    const found = files
      .filter((file) => !relative(join(root, "design"), file).startsWith("tokens"))
      .flatMap((file) =>
        readFileSync(file, "utf8")
          .split("\n")
          .map((line, index) => ({ file: relative(root, file), line: index + 1, text: line }))
          .filter(({ text }) => COLOUR.test(text.replace(/\/\*.*?\*\//g, "")) && !/^\s*(\/\/|\*)/.test(text))
          .map(({ file, line, text }) => `${file}:${line}: ${text.trim()}`),
      );
    expect(found).toEqual([]);
  });
});

describe("useResource", () => {
  const options = { now: () => "2026-12-10T00:00:00Z" };
  const deferred = <T,>() => {
    let resolve: (value: T) => void = noop;
    let reject: (error: unknown) => void = noop;
    const promise = new Promise<T>((yes, no) => {
      resolve = yes;
      reject = no;
    });
    return { promise, resolve, reject };
  };

  it("loads once with nothing to show, then keeps the data with stale on a second read", async () => {
    const second = deferred<{ n: number }>();
    const load = vi.fn().mockResolvedValueOnce({ n: 1 }).mockReturnValueOnce(second.promise);
    const { result } = renderHook(() => useResource(load, options));
    expect(result.current.state).toMatchObject({ status: "loading", data: null, stale: false });
    await waitFor(() => expect(result.current.state.status).toBe("full"));
    expect(result.current.state).toMatchObject({ data: { n: 1 }, stale: false, fetched_at: "2026-12-10T00:00:00Z" });

    act(() => result.current.refresh());
    expect(result.current.state).toMatchObject({ data: { n: 1 }, stale: true });
    await act(async () => second.resolve({ n: 2 }));
    await waitFor(() => expect(result.current.state.stale).toBe(false));
    expect(result.current.state.data).toEqual({ n: 2 });
  });

  it("keeps the data, stale, with the error when the second read fails", async () => {
    const load = vi.fn().mockResolvedValueOnce({ n: 1 }).mockRejectedValueOnce(new ApiError({ code: "BOOM", message: "No answer.", problems: [], retryable: true, command: null }));
    const { result } = renderHook(() => useResource(load, options));
    await waitFor(() => expect(result.current.state.status).toBe("full"));
    act(() => result.current.refresh());
    await waitFor(() => expect(result.current.state.error).not.toBeNull());
    expect(result.current.state).toMatchObject({ data: { n: 1 }, stale: true });
    expect(result.current.state.error?.code).toBe("BOOM");
  });

  it("shows the error with no data when the first read fails, and loads again on retry", async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce({ n: 1 });
    const { result } = renderHook(() => useResource(load, options));
    await waitFor(() => expect(result.current.state.status).toBe("error"));
    expect(result.current.state.data).toBeNull();
    act(() => result.current.retry());
    expect(result.current.state.status).toBe("loading");
    await waitFor(() => expect(result.current.state.status).toBe("full"));
  });

  it("marks a long first read slow after 10 s", async () => {
    vi.useFakeTimers();
    const never = new Promise<never>(() => undefined);
    const { result } = renderHook(() => useResource(() => never, options));
    act(() => {
      vi.advanceTimersByTime(10_000);
    });
    expect(result.current.state).toMatchObject({ status: "loading", slow: true });
    vi.useRealTimers();
  });
});

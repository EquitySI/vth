import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import type { ReactNode } from "react";
import { Dimensions, Pressable, StyleSheet, Text, type TextStyle, type ViewStyle } from "react-native";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { AppShell } from "../appshell";
import { DeviceProvider } from "../device";
import { Badge } from "../feedback";
import { Screen } from "../layout";
import { AddButton, BottomSheet, ChoiceSheet, DockCard, Dot, FloatingBar, GroupList, Inline, Monogram, Parts, Section, WideButton } from "../mobile";
import { PopupSheet } from "../menu";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import { MODES, noop, renderIn, wrap } from "./harness";

describe("the large title", () => {
  const draw = (platform: "app" | "pc") =>
    renderIn(
      <DeviceProvider value={{ platform, widthClass: platform === "app" ? "phone" : "tabletWide" }}>
        <Screen title="Bots" large subtitle="As of now" back={{ label: "Back to list", onPress: noop }} dock={<Text>floating</Text>}>
          <Text>body</Text>
        </Screen>
      </DeviceProvider>,
    );

  it("is the app's large page title, and holds what floats", async () => {
    await draw("app");
    expect(screen.getByRole("header", { name: "Bots" })).toBeTruthy();
    expect(screen.getByText("floating")).toBeTruthy();
    expect(screen.getByText("As of now")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Back to list" })).toBeTruthy();
  });

  it("is the ordinary header on the PC's platform, with nothing floating", async () => {
    await draw("pc");
    expect(screen.queryByText("floating")).toBeNull();
    expect(screen.getByRole("header", { name: "Bots" })).toBeTruthy();
  });

  it("names the computer under the title when the shell lends it, and pressing it leads on", async () => {
    const onPress = jest.fn();
    await renderIn(
      <AppShell destinations={[{ id: "agents", label: "Agents", icon: "bot" }]} active="agents" onNavigate={noop} host={{ name: "workstation", word: "Reconnecting", tone: "warning", onPress }}>
        <Screen title="Agents" large host>
          <Text>body</Text>
        </Screen>
      </AppShell>,
    );
    expect(screen.getAllByText("Reconnecting").length).toBeGreaterThan(0);
    await fireEvent.press(screen.getByRole("button", { name: "workstation, Reconnecting" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});

describe("a section", () => {
  it("names itself with its count and a way to the whole list", async () => {
    const onPress = jest.fn();
    await renderIn(
      <Section label="Latest runs" count={5} link={{ label: "See all", context: "runs", onPress }}>
        <Text>rows</Text>
      </Section>,
    );
    expect(screen.getByRole("header", { name: "Latest runs" })).toBeTruthy();
    expect(screen.getByText("5")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "See all runs" }));
    expect(onPress).toHaveBeenCalledTimes(1);
    // A hidden text inside a text is drawn on Android and keeps its width on iOS, so the rest is in the name alone.
    expect(within(screen.getByRole("button", { name: "See all runs" })).getByText("See all")).toHaveTextContent("See all", { exact: true });
  });
});

describe("a grouped list", () => {
  it("makes the whole row one target, with its own control outside it", async () => {
    const onOpen = jest.fn();
    const onHalt = jest.fn();
    await renderIn(
      <GroupList
        label="Accounts"
        rows={[
          {
            id: "a",
            title: "binance:main",
            second: "Trading",
            time: "2 h",
            onPress: onOpen,
            openLabel: "Open account",
            action: (
              <Pressable accessibilityRole="button" accessibilityLabel="Halt" onPress={onHalt}>
                <Text>Halt</Text>
              </Pressable>
            ),
          },
        ]}
      />,
    );
    const row = screen.getByRole("button", { name: /binance:main.*Trading.*Open account/ });
    expect(within(row).queryByRole("button", { name: "Halt" })).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Halt" }));
    expect(onOpen).not.toHaveBeenCalled();
    await fireEvent.press(row);
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("marks a chosen row, a row that cannot be chosen and the open one", async () => {
    await renderIn(
      <GroupList
        label="Bots"
        rows={[
          { id: "a", title: "Researcher", checked: true, onPress: noop },
          { id: "b", title: "Risk", disabled: true, checked: false },
          { id: "c", title: "Open bot", current: true, onPress: noop },
        ]}
      />,
    );
    expect(screen.getByRole("button", { name: "Researcher" }).props.accessibilityState).toMatchObject({ checked: true });
    expect(screen.getByRole("button", { name: "Open bot" }).props["aria-pressed"]).toBeUndefined();
    expect(screen.getByRole("button", { name: "Risk" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open bot" })).toBeSelected();
  });

  it("draws a fact as text, not a button", async () => {
    await renderIn(<GroupList label="About" rows={[{ id: "h", title: "Answers with", value: "codex · reasoning medium" }]} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("codex · reasoning medium")).toBeTruthy();
  });
});

describe("a status dot and a monogram", () => {
  it("always has its word, drawn or read", async () => {
    await renderIn(
      <>
        <Dot tone="success" label="Idle" />
        <Dot bare tone="danger" label="Failed" />
      </>,
    );
    expect(screen.getByText("Idle")).toBeTruthy();
    expect(screen.getByText("Failed")).toBeTruthy();
  });

  it("takes the first letter, also outside the basic plane", async () => {
    await renderIn(<Monogram name=" 𝒜lpha" />);
    expect(screen.getByText("𝒜", { includeHiddenElements: true })).toBeTruthy();
  });
});

describe("what floats", () => {
  it("has the filter, the search and the add button only where given", async () => {
    const onChange = jest.fn();
    const onAdd = jest.fn();
    const onFilter = jest.fn();
    const view = await renderIn(<FloatingBar search={{ label: "Find a bot", value: "", onChange }} />);
    expect(screen.queryByRole("button")).toBeNull();
    await fireEvent.changeText(screen.getByLabelText("Find a bot"), "risk");
    expect(onChange).toHaveBeenCalledWith("risk");
    await view.rerender(wrap(<FloatingBar filter={{ label: "Filters", onPress: onFilter }} add={{ label: "New chat", onPress: onAdd }} />));
    expect(screen.queryByLabelText("Find a bot")).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Filters" }));
    await fireEvent.press(screen.getByRole("button", { name: "New chat" }));
    expect(onFilter).toHaveBeenCalledTimes(1);
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it("has an add button that names what it opens", async () => {
    await renderIn(<AddButton label="New chat" onPress={noop} />);
    expect(screen.getByRole("button", { name: "New chat" })).toBeTruthy();
  });
});

describe("the sheet", () => {
  it("closes on Close, on a press outside it and on the back button", async () => {
    const onClose = jest.fn();
    await renderIn(
      <BottomSheet title="New chat" subtitle="Pick who to talk to" onClose={onClose}>
        <Text>rows</Text>
      </BottomSheet>,
    );
    expect(screen.getByLabelText("New chat")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Close" }));
    await fireEvent.press(screen.getByTestId("sheet-outside", { includeHiddenElements: true }));
    await act(async () => screen.getByTestId("bottom-sheet").props.onRequestClose());
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it("takes no focus outside itself, which Android would show as a darker band over the shade", async () => {
    await renderIn(
      <BottomSheet title="New chat" onClose={noop}>
        <Text>rows</Text>
      </BottomSheet>,
    );
    expect(screen.getByTestId("sheet-outside", { includeHiddenElements: true }).props.focusable).toBe(false);
    await cleanup();
    await renderIn(
      <PopupSheet title="Pick one" onClose={noop}>
        <Text>rows</Text>
      </PopupSheet>,
    );
    expect(screen.getByTestId("sheet-outside", { includeHiddenElements: true }).props.focusable).toBe(false);
  });

  it("stays while what it asked for is on its way", async () => {
    const onClose = jest.fn();
    await renderIn(
      <BottomSheet title="New chat" onClose={onClose} dismissible={false}>
        <Text>rows</Text>
      </BottomSheet>,
    );
    await fireEvent.press(screen.getByTestId("sheet-outside", { includeHiddenElements: true }));
    await act(async () => screen.getByTestId("bottom-sheet").props.onRequestClose?.());
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("has Back and Done for steps and a search for a long list", async () => {
    const back = jest.fn();
    const done = jest.fn();
    await renderIn(
      <BottomSheet title="Pick" onClose={noop} back={back} done={done} search={{ label: "Search", value: "", onChange: noop }}>
        <Text>rows</Text>
      </BottomSheet>,
    );
    await fireEvent.press(screen.getByRole("button", { name: "Back" }));
    await fireEvent.press(screen.getByRole("button", { name: "Done" }));
    expect(back).toHaveBeenCalledTimes(1);
    expect(done).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Search")).toBeTruthy();
  });
});

describe("a line of several things", () => {
  it("puts a dot between the ones it has", async () => {
    await renderIn(<Parts items={["Idle", null, "Head", "codex"]} />);
    expect(screen.getByText("Idle · Head · codex")).toBeTruthy();
  });
});

describe.each(MODES)("the controls of the new look in the %s theme", (mode) => {
  it("draw", async () => {
    await renderIn(
      <>
        <Section label="Section" count={2}>
          <GroupList label="List" rows={[{ id: "a", title: "Row", second: "Second", onPress: noop }]} />
        </Section>
        <DockCard label="Picked">
          <WideButton label="Open" icon="chevronRight" onPress={noop} />
        </DockCard>
        <FloatingBar search={{ label: "Find", value: "", onChange: noop }} filter={{ label: "Filters", onPress: noop }} add={{ label: "New", onPress: noop }} />
        <ChoiceSheet title="Choose" fields={[{ id: "f", label: "Kind", value: "a", options: [{ value: "a", label: "A" }], onChange: noop }]} onClose={noop} />
        <BottomSheet title="Sheet" onClose={noop}>
          <Dot tone="info" label="Info" />
          <Monogram name="Bot" />
        </BottomSheet>
      </>,
      mode,
    );
    for (const name of ["Section", "Row", "Open", "Kind", "Sheet", "Info"]) {
      expect(screen.getAllByText(name, { includeHiddenElements: true }).length).toBeGreaterThan(0);
    }
  });
});

describe("a line of a row that begins with a dot", () => {
  const LONG = "Finished · Demo researcher · x2 · 22 min ago";
  const flat = (node: { props: { style?: unknown } }) => (StyleSheet.flatten(node.props.style as ViewStyle) ?? {}) as ViewStyle;
  /** The phone's own text size, over the size picked in the app. */
  const phoneText = (fontScale: number) => {
    const window = { width: 390, height: 844, scale: 2, fontScale };
    Dimensions.set({ window, screen: window });
  };
  beforeEach(() => phoneText(1));
  afterEach(() => setWidth(390));
  const row = (id: string, meta: ReactNode) => <GroupList label="Activity" rows={[{ id, title: "Run", meta, onPress: noop }]} />;

  it.each([
    ["alone", <Dot key="d" tone="success" label={LONG} />],
    ["beside a badge", <Inline key="i"><Dot tone="success" label={LONG} /><Badge label="New" /></Inline>],
  ])("lets its words take a second line and cuts them at their own end, %s", async (_where, meta) => {
    await renderIn(row("a", meta));
    const words = screen.getByText(LONG);
    expect(words.props.numberOfLines).toBe(2);
    for (let over = words.parent; over; over = over.parent) {
      expect(over.type).not.toBe("Text");
    }
  });

  it.each([
    [1, 1, 2],
    [1.3, 1, 2],
    [1, 1.3, 2],
    [1.3, 1.3, undefined],
    [1.3, 2, undefined],
  ])("does not cut the time at its end: text %s in the app and %s in the phone, limit %s", async (size, phone, limit) => {
    phoneText(phone);
    await renderIn(<TextScaleContext.Provider value={size}>{row("a", <Dot tone="success" label={LONG} />)}</TextScaleContext.Provider>);
    expect(screen.getByText(LONG).props.numberOfLines).toBe(limit);
  });

  it.each([["normal", 1, 1], ["largest", 1.3, 1], ["largest, on a phone with large text", 1.3, 1.5]])("has the dot in the middle of the first line at the %s text", async (_size, size, phone) => {
    phoneText(phone);
    await renderIn(<TextScaleContext.Provider value={size}>{row("a", <Dot tone="success" label={LONG} />)}</TextScaleContext.Provider>);
    const words = screen.getByText(LONG);
    const line = words.parent!;
    const [slot] = line.children as (typeof words)[];
    const { fontSize, lineHeight } = StyleSheet.flatten(words.props.style as TextStyle) ?? {};
    expect(flat(line).alignItems).toBe("flex-start");
    expect(flat(slot!)).toMatchObject({ justifyContent: "center", height: lineHeight! * phone });
    expect(lineHeight).toBeGreaterThan(fontSize! * 1.2);
  });

  it("does not limit the words of a dot outside of a row", async () => {
    await renderIn(<Dot tone="success" label={LONG} />);
    expect(screen.getByText(LONG).props.numberOfLines).toBeUndefined();
  });
});

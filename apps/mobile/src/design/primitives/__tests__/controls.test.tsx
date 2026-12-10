import { screen } from "@testing-library/react-native";
import * as kit from "..";
import { GALLERY } from "./gallery";
import { MODES, noop, renderIn } from "./harness";

// What the index exports that is not a control: hooks, helpers and constants.
const NOT_CONTROLS = new Set([
  "LANGUAGES",
  "LINE_DASHES",
  "LOCAL_ZONE",
  "badgeCount",
  "bellName",
  "isAppAddress",
  "pointerTime",
  "useDevice",
  "useLang",
  "usePlatformForViewport",
  "useT",
  "useViewportWidth",
  "widthClassOf",
]);

// A control that draws nothing until something happens.
const DRAWS_NOTHING_AT_FIRST = new Set(["UpdatingMark"]);

const controls = Object.keys(kit).filter((name) => !NOT_CONTROLS.has(name));

describe("the kit's index", () => {
  it("has a control, in the gallery of this test, for every name it exports", () => {
    expect(controls.filter((name) => !(name in GALLERY))).toEqual([]);
    expect(Object.keys(GALLERY).filter((name) => !controls.includes(name))).toEqual([]);
  });

  it("exports components and functions only, never an object a screen could change", () => {
    for (const name of controls) {
      expect([name, typeof (kit as Record<string, unknown>)[name]]).toEqual([name, "function"]);
    }
  });
});

describe.each(MODES)("every control, in the %s theme", (mode) => {
  it.each(Object.keys(GALLERY))("%s draws", async (name) => {
    const draw = GALLERY[name];
    if (!draw) {
      throw new Error(`no gallery entry for ${name}`);
    }
    const view = await renderIn(draw(), mode);
    if (!DRAWS_NOTHING_AT_FIRST.has(name)) {
      expect(view.toJSON()).not.toBeNull();
    }
    await view.unmount();
  });
});

describe("the catalog in a control", () => {
  it("shows a Button's words in Vietnamese when the app's language is Vietnamese, and its context as it is", async () => {
    await renderIn(<kit.Button label="Cancel" context="mom_20" onPress={noop} />, "light", "vi");
    expect(screen.getByRole("button", { name: "Hủy mom_20" })).toBeTruthy();
    expect(screen.getByText("Hủy")).toBeTruthy();
  });

  it("leaves English as it is", async () => {
    await renderIn(<kit.Button label="Cancel" onPress={noop} />);
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
  });

  it("translates the parts of a line joined, but not code", async () => {
    await renderIn(
      <>
        <kit.Text>
          {3} of {7}
        </kit.Text>
        <kit.Code label="Sign-in command">Cancel</kit.Code>
      </>,
      "light",
      "vi",
    );
    expect(screen.getByText("3/7")).toBeTruthy();
    expect(screen.getByLabelText("Lệnh đăng nhập")).toBeTruthy();
    expect(screen.getByText("Cancel")).toBeTruthy();
  });
});

describe("a slot that takes a node", () => {
  it("takes plain words too, where a screen gives them", async () => {
    await renderIn(
      <>
        <kit.EmptyState title="Nothing">Create one with New bot.</kit.EmptyState>
        <kit.Dialog title="Delete" actions={null} onClose={noop} note="This cannot be undone.">
          Delete this alpha?
        </kit.Dialog>
        <kit.Disclosure summary="Sent with it" defaultOpen>
          the page
        </kit.Disclosure>
        <kit.RowList label="Rows" items={[{ id: "a", primary: "A", trailing: "2 h", below: "details", action: "act" }]} />
        <kit.SettingRow label="Name">a value</kit.SettingRow>
        <kit.Sheet label="Rules" summary="three rules">
          read them
        </kit.Sheet>
      </>,
    );
    for (const words of ["Create one with New bot.", "Delete this alpha?", "This cannot be undone.", "the page", "2 h", "details", "act", "a value", "three rules", "read them"]) {
      expect([words, screen.queryAllByText(words, { includeHiddenElements: true }).length > 0]).toEqual([words, true]);
    }
  });
});

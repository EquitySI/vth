import { useState } from "react";
import { TextInput } from "react-native";
import { act, cleanup, screen, within } from "@testing-library/react-native";
import { button, open, press, pressTwice, settle, turn, type, wait } from "../../agents/__tests__/app";
import { RemoteError } from "../../../api/errors";
import { world, type World } from "../../agents/__tests__/world";
import { renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { ACTIVITY_PAGE } from "../../activity/activity";
import { ALERTS } from "../../activity/__tests__/pictures";
import { livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { BesideList } from "../BesideList";

// The device is turned while something is open: the list, what is open in it and every sheet stay, with what was typed. The
// places that need the real router (Settings, Computers) and the chats have their turn in their own tests.

const UPRIGHT = 800;
const ON_ITS_SIDE = 1280;
const PHONE = 390;
const PHONE_ON_ITS_SIDE = 844;
const HIDDEN = { includeHiddenElements: true };

const ACCOUNT = "/live?account=binance%3Amain";
const inQuestion = (name: string) => within(screen.getByTestId("dialog", HIDDEN)).getByRole("button", { name, ...HIDDEN });

/** Turns there and back, and looks after each turn. */
async function thereAndBack(from: number, to: number, look: () => void) {
  look();
  for (const width of [to, from]) {
    await turn(width);
    look();
  }
}

beforeEach(() => {
  jest.useFakeTimers();
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

describe("a list and what is open in it", () => {
  const Field = ({ name }: { name: string }) => {
    const [text, setText] = useState("");
    return <TextInput accessibilityLabel={name} value={text} onChangeText={setText} />;
  };
  interface Draw { detail?: boolean; first?: boolean; from?: "tablet" }
  const Pair = ({ detail = false, first = false, from }: Draw) => (
    <BesideList
      from={from}
      list={<Field name="In the list" />}
      detail={detail ? <Field name="In what is open" /> : undefined}
      first={first ? <Field name="In the first" /> : undefined}
      hint={{ icon: "bot", title: "Nothing is open", text: "Tap one." }}
    />
  );
  const field = (name: string) => screen.queryByLabelText(name, HIDDEN);
  const isSeen = (name: string) => screen.queryByLabelText(name) !== null;
  const draw = async (width: number, props: Draw) => {
    setWidth(width);
    const { rerender } = await renderIn(<Pair {...props} />);
    return (next: Draw) => rerender(wrap(<Pair {...next} />));
  };

  it.each([
    ["a tablet", undefined, ON_ITS_SIDE, UPRIGHT],
    ["a tablet on the agents", "tablet", ON_ITS_SIDE, UPRIGHT],
    ["a phone on the agents", "tablet", PHONE_ON_ITS_SIDE, PHONE],
  ] as const)("keeps both on %s that stood on its side", async (_name, from, wide, narrow) => {
    await draw(wide, { detail: true, from });
    await type("In the list", "one");
    await type("In what is open", "two");
    const both = [field("In the list"), field("In what is open")];
    for (const width of [narrow, wide]) {
      await turn(width);
      expect([field("In the list") === both[0], field("In what is open") === both[1]]).toEqual([true, true]);
      expect(field("In the list")?.props.value).toBe("one");
      expect(isSeen("In what is open")).toBe(true);
    }
  });

  it.each([
    ["a tablet", undefined, UPRIGHT, ON_ITS_SIDE],
    ["a phone on the agents", "tablet", PHONE, PHONE_ON_ITS_SIDE],
  ] as const)("keeps what is in front on %s that was held upright", async (_name, from, narrow, wide) => {
    await draw(narrow, { detail: true, from });
    await type("In what is open", "two");
    expect(field("In the list")).toBeNull();
    const open = field("In what is open");
    await thereAndBack(narrow, wide, () => {
      expect(field("In what is open") === open).toBe(true);
      expect(open?.props.value).toBe("two");
    });
    await cleanup();

    await draw(narrow, { from });
    await type("In the list", "one");
    const list = field("In the list");
    await thereAndBack(narrow, wide, () => expect(field("In the list") === list).toBe(true));
    expect(screen.queryByText("Nothing is open", HIDDEN)).toBeNull();
  });

  it("shows one at a time upright: the one behind is not read out, and goes when something is closed or opened", async () => {
    const put = await draw(ON_ITS_SIDE, { detail: true });
    await turn(UPRIGHT);
    expect([isSeen("In the list"), isSeen("In what is open")]).toEqual([false, true]);
    await put({});
    expect([isSeen("In the list"), field("In what is open")]).toEqual([true, null]);
    await put({ detail: true });
    expect([field("In the list"), isSeen("In what is open")]).toEqual([null, true]);
  });

  it("keeps the first page, which stands beside the list before a choice, behind the list", async () => {
    await draw(ON_ITS_SIDE, { first: true });
    await type("In the first", "words");
    await turn(UPRIGHT);
    expect([isSeen("In the list"), isSeen("In the first")]).toEqual([true, false]);
    expect(field("In the first")?.props.value).toBe("words");
    await turn(ON_ITS_SIDE);
    expect(isSeen("In the first")).toBe(true);
    expect(field("In the first")?.props.value).toBe("words");
    await cleanup();

    await draw(UPRIGHT, { first: true });
    expect(field("In the first")).toBeNull();
  });
});

describe("the places of the app", () => {
  let pc: World;
  beforeEach(() => {
    pc = world();
  });

  it.each([
    ["on its side", ON_ITS_SIDE, UPRIGHT],
    ["held upright", UPRIGHT, ON_ITS_SIDE],
  ])("Schedules: New schedule keeps its words, %s first", async (_name, from, to) => {
    await open(pc, "/agents/schedules", { width: from });
    await press("New schedule");
    await type("Name", "Turn");
    await type("Task", "Say hello.");
    await thereAndBack(from, to, () => {
      expect(screen.getByLabelText("Name").props.value).toBe("Turn");
      expect(screen.getByLabelText("Task").props.value).toBe("Say hello.");
      expect(screen.getAllByTestId("bottom-sheet")).toHaveLength(1);
    });
    expect(pc.changes()).toEqual([]);
  });

  it("Schedules: the filters of the list stay open while a schedule is open beside it", async () => {
    await open(pc, "/agents/schedules?schedule=scout%3Amorning", { width: ON_ITS_SIDE });
    await press("Filter schedules");
    await thereAndBack(ON_ITS_SIDE, UPRIGHT, () => expect(screen.getAllByTestId("bottom-sheet", HIDDEN)).toHaveLength(1));
  });

  it.each([
    ["a tablet", ON_ITS_SIDE, UPRIGHT],
    ["a phone", PHONE, PHONE_ON_ITS_SIDE],
  ])("Agents: the sheets and the soul keep their words on %s", async (_name, from, to) => {
    await open(pc, "/agents", { width: from });
    await press("New agent");
    await press(/^Blank agent/);
    await type("Name", "Macro reader");
    await thereAndBack(from, to, () => expect(screen.getByLabelText("Name").props.value).toBe("Macro reader"));
    await cleanup();

    await open(pc, "/agents/scout?tab=settings", { width: from });
    await press("Edit agent");
    await type("What it does", "Reads the news.");
    await thereAndBack(from, to, () => expect(screen.getByLabelText("What it does").props.value).toBe("Reads the news."));
    await cleanup();

    await open(pc, "/agents/scout?tab=soul", { width: from });
    await type("Who it is and how it speaks", "Short words.");
    const field = screen.getByLabelText("Who it is and how it speaks");
    await thereAndBack(from, to, () => expect(screen.getByLabelText("Who it is and how it speaks") === field).toBe(true));
    expect(button("Save")).toBeTruthy();
    expect(pc.changes()).toEqual([]);
  });

  it.each([
    ["on its side", ON_ITS_SIDE, UPRIGHT],
    ["held upright", UPRIGHT, ON_ITS_SIDE],
  ])("Live: the question of the list and of an account stays, and one press sends one halt, %s first", async (_name, from, to) => {
    const live = livePc();
    const halts = () => live.sent().filter((argv) => wordsOf(argv) === "connectors halt");
    await open(live, "/live", { width: from });
    await press("Halt binance:main");
    await thereAndBack(from, to, () => expect(screen.getByText("Halt binance:main?")).toBeTruthy());
    await press("Cancel");

    await press(/Open binance:main$/);
    await press("Halt account binance:main");
    await thereAndBack(from, to, () => expect(screen.getByText("Halt binance:main?")).toBeTruthy());
    expect(halts()).toEqual([]);
    await pressTwice(inQuestion("Halt binance:main"));
    expect(halts()).toHaveLength(1);
  });

  it("Live: a halt that is on its way while the tablet turns is sent once, and its failure is told once", async () => {
    let fail = (): void => undefined;
    const live = livePc({ "connectors halt": () => new Promise((_resolve, reject) => (fail = () => reject(new RemoteError("NETWORK", "The connection dropped.")))) });
    const halts = () => live.sent().filter((argv) => wordsOf(argv) === "connectors halt");
    await open(live, ACCOUNT, { width: ON_ITS_SIDE });
    // One from the list, behind the account when it is upright; then one from the account itself.
    for (const [name, sent] of [["Halt binance:main", 1], ["Halt account binance:main", 2]] as const) {
      await press(name);
      await pressTwice(inQuestion("Halt binance:main"));
      await turn(UPRIGHT);
      expect(screen.getByText("Halt binance:main?", HIDDEN)).toBeTruthy();
      await act(async () => fail());
      await settle();
      for (const width of [UPRIGHT, ON_ITS_SIDE]) {
        await turn(width);
        expect(screen.getAllByText("The halt of binance:main is not confirmed", HIDDEN)).toHaveLength(1);
      }
      await wait(600_000);
      expect(halts()).toHaveLength(sent);
      await press("Cancel");
      expect(screen.queryByText("The halt of binance:main is not confirmed", HIDDEN)).toBeNull();
    }
  });

  it("Activity: what is open stays, is read once, and so does how far the list was opened", async () => {
    const alert = { ...ALERTS["live_halted"]!, agent_id: null, session: null } as World["activity"][number];
    pc.activity = Array.from({ length: 3 * ACTIVITY_PAGE }, (_, n) => ({ ...alert, id: `al_${n}`, title: `Entry ${n}`, read: false }));
    await open(pc, "/activity", { width: ON_ITS_SIDE });
    await press(/^Show \d+ more$/);
    const last = new RegExp(`Entry ${ACTIVITY_PAGE + 1}\\b`);
    await press(last);
    await thereAndBack(ON_ITS_SIDE, UPRIGHT, () => {
      expect(screen.getByText("Details")).toBeTruthy();
      expect(screen.getAllByRole("button", { name: last, ...HIDDEN }).length).toBeGreaterThan(0);
    });
    expect(pc.commands()).toEqual([`activity read -- al_${ACTIVITY_PAGE + 1}`]);
  });
});

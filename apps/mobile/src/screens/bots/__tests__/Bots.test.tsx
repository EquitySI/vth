import { AppState, StyleSheet } from "react-native";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { createBotsApi } from "../../../api/bots";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { chatApiOf } from "../../chat/ChatScreen";
import { failure, trackAppState } from "../../runs/__tests__/pc";
import { NowProvider } from "../../shared/clock";
import { Bots } from "../Bots";
import { botsPc } from "./pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-21 on the phone: the bots by department, a search bar, and the add button, which starts a chat in one tap
// (Spec 16 section 18.21, Spec 30 section 6.10.9).

let pc: ReturnType<typeof botsPc>;
let app: ReturnType<typeof trackAppState>;

beforeEach(() => {
  pc = botsPc();
  app = trackAppState(AppState, jest.spyOn);
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const open = (navigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Bots api={createBotsApi(pc.transport)} chat={chatApiOf(pc.transport)} navigate={navigate} />
      <UpdatingMark />
    </NowProvider>,
  ).then(() => navigate);

describe("the list", () => {
  it("shows the bots by department, the chief of staff first, and mutes a bot that is off", async () => {
    await open();

    expect(await screen.findByRole("button", { name: /Open Scout$/ })).toBeTruthy();
    const groups = [...new Set(screen.getAllByText(/^(Chief of staff|Research|Trading desk|No department)$/).map((heading) => heading.props.children))];
    expect(groups).toEqual(["Chief of staff", "Research", "Trading desk", "No department"]);
    expect(screen.getByRole("button", { name: /Open Analyst$/ })).toBeTruthy();
    expect(screen.getByText(/Cannot be chatted with/)).toBeTruthy();
    expect(screen.getAllByText(/claude · sonnet/).length).toBeGreaterThan(0);
    // The bot that is off is muted: its name is drawn in the muted ink, the others in the default one.
    const ink = (name: string) => StyleSheet.flatten(screen.getByText(name).props.style).color;
    expect(ink("Trader")).not.toBe(ink("Scout"));
    expect(pc.sent().map((argv) => argv.slice(0, 2).join(" ")).sort()).toEqual(["bots list", "chat sessions", "departments list"]);
  });

  it("opens a bot's page", async () => {
    const navigate = await open();

    await fireEvent.press(await screen.findByRole("button", { name: /Open Scout$/ }));

    expect(navigate).toHaveBeenCalledWith("/bots/scout");
  });

  it("finds a bot by its name", async () => {
    await open();
    await screen.findByRole("button", { name: /Open Scout$/ });

    await fireEvent.changeText(screen.getByLabelText("Find a bot"), "anal");

    expect(screen.getByRole("button", { name: /Open Analyst$/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Open Scout$/ })).toBeNull();
    await fireEvent.changeText(screen.getByLabelText("Find a bot"), "zzz");
    expect(screen.getByText('No bot matches "zzz".')).toBeTruthy();
  });

  it("draws the grouped skeleton while it loads", async () => {
    (pc.run as jest.Mock).mockImplementation(() => new Promise(() => undefined));

    await open();

    expect(screen.getByLabelText("Loading the bots")).toBeTruthy();
  });

  it("says why the bots did not load and reads again on Try again", async () => {
    pc.answers["bots list"] = failure("FORBIDDEN", "This device may not read bots.");
    await open();

    expect(await screen.findByText("This device may not read bots.")).toBeTruthy();
    pc.answers["bots list"] = { items: [], total: 0 };
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("No bots yet")).toBeTruthy();
  });

  it("says that bots are made on the PC, and offers no way to create or edit one", async () => {
    await open();
    await screen.findByRole("button", { name: /Open Scout$/ });

    expect(screen.getByText("Create and edit bots on the PC.")).toBeTruthy();
    expect(screen.queryByText(/New bot|Edit|Delete/)).toBeNull();
  });
});

describe("New chat", () => {
  it("lists the bots and the plain chat, with no harness, model or reasoning picker", async () => {
    await open();
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));

    expect(await screen.findByText("No bot (plain chat)")).toBeTruthy();
    expect(screen.getByText("The chat starts with claude.")).toBeTruthy();
    expect(screen.queryByLabelText(/^(Harness|Model|Reasoning)/)).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("starts a chat with a bot with one tap: `chat sessions new --bot`, then opens it", async () => {
    const navigate = await open();
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));
    await screen.findByText("No bot (plain chat)");

    await fireEvent.press(screen.getAllByText("Scout").at(-1) as never);

    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--bot", "scout"]]);
    expect(navigate).toHaveBeenCalledWith("/chat?session=s_new");
  });

  it("starts a plain chat with the first ready harness: `chat sessions new --harness`", async () => {
    const navigate = await open();
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));

    await fireEvent.press(await screen.findByText("No bot (plain chat)"));

    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--harness", "claude"]]);
    expect(navigate).toHaveBeenCalledWith("/chat?session=s_new");
  });

  it("says when no harness is ready, and starts nothing", async () => {
    pc.answers["chat harnesses"] = { items: [] };
    await open();
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));

    expect(await screen.findByText("No harness is ready on the PC. Set one up there first.")).toBeTruthy();
    expect(pc.sent().some((argv) => argv[2] === "new")).toBe(false);
  });

  it("shows the PC's refusal word for word and keeps the sheet", async () => {
    pc.answers["chat sessions new"] = failure("BOT_DISABLED", "Scout is off.");
    await open();
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));
    await screen.findByText("No bot (plain chat)");

    await fireEvent.press(screen.getAllByText("Scout").at(-1) as never);

    expect(await screen.findByText(/Scout is off\./)).toBeTruthy();
  });
});

describe("a refresh", () => {
  it("keeps the list, says Updating after 250 ms when the person comes back, and says nothing for a poll", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(screen.getAllByText(/Open Scout/).length).toBeGreaterThan(0);

    (pc.run as jest.Mock).mockImplementationOnce(() => new Promise(() => undefined));
    await act(async () => {
      app.send("background");
    });
    await act(async () => {
      app.send("active");
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(UPDATING_WAIT_MS - 50);
    });
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(100);
    });

    expect(screen.getAllByText(/Open Scout/).length).toBeGreaterThan(0);
    expect(screen.getByText("Updating")).toBeTruthy();
  });
});

describe("what runs in the background", () => {
  it("sends nothing on a timer, with the app in front or in the background", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(10);
    });
    const first = pc.run.mock.calls.length;
    expect(first).toBeGreaterThan(0);

    await act(async () => {
      await jest.advanceTimersByTimeAsync(10 * 60_000);
    });
    expect(pc.run.mock.calls.length).toBe(first);

    await act(async () => {
      app.send("background");
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(10 * 60_000);
    });
    expect(pc.run.mock.calls.length).toBe(first);
  });
});

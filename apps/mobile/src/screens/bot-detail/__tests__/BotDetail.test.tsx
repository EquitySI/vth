import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { createBotsApi } from "../../../api/bots";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure } from "../../shared/__tests__/pc";
import { botsPc } from "../../shared/__tests__/botsPc";
import { NowProvider } from "../../shared/clock";
import { BotDetail } from "../BotDetail";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-22 on the phone: a bot, read only, with Chat, its chats, its schedules and the latest runs of them.

let pc: ReturnType<typeof botsPc>;

beforeEach(() => {
  pc = botsPc();
  setWidth(390);
});

afterEach(async () => {
  await cleanup();
});

const open = (id: string, navigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <BotDetail api={createBotsApi(pc.transport)} id={id} navigate={navigate} onBack={jest.fn()} />
    </NowProvider>,
  ).then(() => navigate);

describe("the bot's page", () => {
  it("shows the bot with its Chat button, its chats, its schedules and its latest runs, and no editor", async () => {
    await open("analyst");

    expect(await screen.findByRole("button", { name: /^Chat/ })).toBeTruthy();
    expect(screen.getByText("Analyst")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open this chat$/ })).toBeTruthy();
    // The schedule, and the runs that name it.
    expect(screen.getAllByText("Schedule morning")).toHaveLength(3);
    expect(screen.getByText("Latest runs")).toBeTruthy();
    expect(screen.getByText("The harness did not answer.")).toBeTruthy();
    expect(screen.getAllByText("Research").length).toBeGreaterThan(0);
    expect(screen.getByText("notes.md")).toBeTruthy();
    expect(screen.queryByText(/Settings|Save|Delete bot|Edit/)).toBeNull();
  });

  it("reads the latest runs of this bot with `bots schedules runs` and its schedules with `bots schedules list`, never the board", async () => {
    await open("analyst");
    await screen.findByText("Latest runs");

    const schedules = pc.sent().filter((argv) => argv[1] === "schedules");
    expect(schedules).toEqual(
      expect.arrayContaining([
        ["bots", "schedules", "runs", "--limit", "10", "--", "analyst"],
        ["bots", "schedules", "list", "--", "analyst"],
      ]),
    );
    expect(schedules.every((argv) => argv[argv.length - 1] === "analyst")).toBe(true);
  });

  it("opens a chat of the bot, a schedule, and the chat a run opened", async () => {
    const navigate = await open("analyst");

    await fireEvent.press(await screen.findByRole("button", { name: /Open this chat$/ }));
    expect(navigate).toHaveBeenLastCalledWith("/chat?session=s_analyst");

    await fireEvent.press(screen.getByRole("button", { name: /Open Schedule morning$/ }));
    expect(navigate).toHaveBeenLastCalledWith("/bots/analyst/schedule/morning");

    await fireEvent.press(screen.getAllByRole("button", { name: /Open its chat$/ })[0] as never);
    expect(navigate).toHaveBeenLastCalledWith("/chat?session=s_analyst");

    await fireEvent.press(screen.getByRole("button", { name: /See all/ }));
    expect(navigate).toHaveBeenLastCalledWith("/bots/analyst/schedules");
  });

  it("opens the bot's latest chat from Chat", async () => {
    const navigate = await open("scout");

    await fireEvent.press(await screen.findByRole("button", { name: /^Chat/ }));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/chat?session=s_scout_new"));
    expect(pc.sent().some((argv) => argv[2] === "new")).toBe(false);
  });

  it("starts a chat with the bot when it has none: `chat sessions new --bot`", async () => {
    const navigate = await open("loner");

    await fireEvent.press(await screen.findByRole("button", { name: /^Chat/ }));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/chat?session=s_new"));
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--bot", "loner"]]);
  });

  it("says why a chat did not open, word for word", async () => {
    pc.answers["chat sessions new"] = failure("BOT_DISABLED", "Loner is off.");
    await open("loner");

    await fireEvent.press(await screen.findByRole("button", { name: /^Chat/ }));

    expect(await screen.findByText("Loner is off.")).toBeTruthy();
  });

  it("cannot chat with a bot that is off, and says how to turn it on", async () => {
    await open("trader");

    expect(await screen.findByText("Trader is off")).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Chat/ }).props.accessibilityState).toMatchObject({ disabled: true });
    expect(screen.getByText("vth bots enable trader")).toBeTruthy();
  });

  it("draws the detail skeleton while it loads", async () => {
    (pc.run as jest.Mock).mockImplementation(() => new Promise(() => undefined));

    await open("analyst");

    expect(screen.getByLabelText("Loading the bot")).toBeTruthy();
  });

  it("says why the bot did not load and reads again on Try again", async () => {
    pc.answers["bots show"] = failure("BOT_NOT_FOUND", "No bot named ghost.");
    await open("ghost");

    expect(await screen.findByText("No bot named ghost.")).toBeTruthy();
    pc.answers["bots show"] = botsPc().answers["bots show"] as never;
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("button", { name: /^Chat/ })).toBeTruthy();
  });

  it("has no chat and no schedule to show for a bot without them", async () => {
    pc.answers["chat sessions list"] = { items: [] };
    pc.answers["bots schedules list"] = { items: [], total: 0, scheduler: { enabled: true, running: true } };
    pc.answers["bots schedules runs"] = { bot_id: "loner", schedule_id: null, items: [], total: 0 };
    await open("loner");

    expect(await screen.findByText("No chat yet. Its Home chat starts when you first talk to it.")).toBeTruthy();
    expect(screen.getAllByText("This bot has no schedule.").length).toBeGreaterThan(0);
  });
});

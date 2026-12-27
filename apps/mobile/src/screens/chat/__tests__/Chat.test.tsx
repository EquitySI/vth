import { AppState, BackHandler } from "react-native";
import * as Clipboard from "expo-clipboard";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import type { CliEvent } from "../../../api/transport";
import { RemoteError } from "../../../api/errors";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure, trackAppState } from "../../shared/__tests__/pc";
import { CHAT, HOLD_MS, NOW, TALK, TURN_START, box, button, computer, goTo, messageOf, noButton, openPlace, settle, wait, work, write, type Computer } from "./place";

jest.mock("expo-clipboard", () => ({ setStringAsync: jest.fn(async () => true) }));

// What the open chat does (Spec 16 section 18.24, Spec 30 section 6.10.9): one message for one press, a reply that outlives the
// screen, and what is read again and when. How each state looks is in states.test.tsx.

let on: Computer;

beforeEach(() => {
  jest.useFakeTimers({ now: NOW });
  on = computer();
  setWidth(390);
});
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
  jest.useRealTimers();
});

const delta = (text: string, seq: number) => ({ event: "delta", text, seq }) as CliEvent;
const lists = () => on.pc.sent().filter((argv) => argv[2] === "list").length;
const shows = () => on.pc.sent().filter((argv) => argv[2] === "show").length;
const twice = async (name: string) => {
  const { onClick } = button(name).props;
  await act(async () => {
    // Both presses are handled before the screen is drawn again.
    onClick?.();
    onClick?.();
  });
  await settle();
};

describe("one press, one message", () => {
  it("SEND-R1 sends one message for two quick taps on Send, and its reply runs to the end", async () => {
    await openPlace(on);
    await fireEvent.changeText(box(), "Go");
    await twice("Send");
    await on.tell(TURN_START, delta("Working", 2));
    await fireEvent.press(button(/^(Sending|Stop)$/));
    await wait(300);
    await fireEvent.press(button(/^(Sending|Stop)$/));
    expect(on.texts()).toEqual(["Go"]);
    expect(on.streams.cancels).not.toHaveBeenCalled();
  });

  it("SEND-R1 queues one text for two quick taps on Queue, and stops nothing", async () => {
    await openPlace(on);
    await write("Go");
    await on.tell(TURN_START);
    await wait(HOLD_MS);
    await fireEvent.changeText(box(), "Then this");
    await twice("Queue");
    await fireEvent.press(button("Stop"));
    expect(screen.getByText("Queued follow-ups (1)")).toBeTruthy();
    expect(on.streams.cancels).not.toHaveBeenCalled();
  });

  it("SEND-R1 stops once for two quick taps on Stop, and sends nothing of what is typed", async () => {
    await openPlace(on);
    await write("Go");
    await on.tell(TURN_START);
    await wait(HOLD_MS);
    await fireEvent.changeText(box(), "Not yet");
    await twice("Stop");
    await on.cancelled();
    await fireEvent.press(button(/^(Send|Sending|Queue|Stop)$/));
    await wait(HOLD_MS);
    expect(on.streams.cancels).toHaveBeenCalledTimes(1);
    expect(on.texts()).toEqual(["Go"]);
    expect(box().props.value).toBe("Not yet");
  });

  it("SEND-R2 sends the next message when the reply before it has ended", async () => {
    await openPlace(on);
    for (const text of ["One", "Two"]) {
      await write(text);
      await on.tell(TURN_START);
      await on.ends("s_1", text, `Reply ${text}`);
      await wait(HOLD_MS);
      expect(screen.getByText(`Reply ${text}`)).toBeTruthy();
    }
    expect(on.texts()).toEqual(["One", "Two"]);
    expect(noButton("Stop")).toBeNull();
  });

  it("sends the text the person typed unchanged, spaces and all, and names no harness", async () => {
    await openPlace(on);
    await write("  two  spaces\n ");
    expect(on.streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_1", "  two  spaces\n "]]);
    expect(box().props.value).toBe("");
  });

  it("takes no message over the limit, and says how much is too much", async () => {
    await openPlace(on);
    await fireEvent.changeText(box(), "x".repeat(65_537));
    expect(button("Send")).toBeDisabled();
    expect(screen.getByText(/^65,537.*65,536 characters\. Shorten the message to send it\.$/)).toBeTruthy();
  });
});

describe("the reply", () => {
  it("is read again when it is over, with one row for the question and one for the answer", async () => {
    await openPlace(on);
    await write("And the fees?");
    expect(screen.getAllByText("And the fees?")).toHaveLength(1);
    await on.tell(TURN_START, delta("Less", 2));
    const before = shows();
    await on.ends("s_1", "And the fees?", "Less than last week.");
    expect(shows()).toBe(before + 1);
    expect(screen.getAllByText("And the fees?")).toHaveLength(1);
    expect(screen.getAllByText("Less than last week.")).toHaveLength(1);
  });

  it("goes on when the chat is left, and is there again, with what waits, when it opens", async () => {
    await openPlace(on);
    await write("Go");
    await on.tell(TURN_START, delta("Working", 2));
    await wait(HOLD_MS);
    await write("Then this", "Queue");
    await fireEvent.press(button("Chats"));
    await on.tell(delta(" on it", 3));
    expect(on.streams.cancels).not.toHaveBeenCalled();

    await goTo("/chat?session=s_1");
    await settle();
    expect(screen.getByText("Working on it")).toBeTruthy();
    expect(button("Stop")).toBeTruthy();
    expect(screen.getByText("Queued follow-ups (1)")).toBeTruthy();
    await on.ends("s_1", "Go", "Done.");
    expect(on.texts()).toEqual(["Go", "Then this"]);
  });

  it("keeps the pause of the list while the person looks elsewhere", async () => {
    await openPlace(on);
    await write("Go");
    await on.tell(TURN_START);
    await wait(HOLD_MS);
    await write("Then this", "Queue");
    await wait(HOLD_MS);
    await fireEvent.press(button("Stop"));
    await on.cancelled();
    await goTo("/chat");
    await wait(60_000);
    await goTo("/chat?session=s_1");
    await settle();
    expect(screen.getByText("Paused: Send now or Resume")).toBeTruthy();
    expect(on.texts()).toEqual(["Go"]);
  });

  it("keeps why it failed meanwhile", async () => {
    await openPlace(on);
    await write("Go");
    await goTo("/chat");
    await on.tell(TURN_START, { event: "error", seq: 2, error: { code: "HARNESS_FAILED", message: "The harness crashed." } } as CliEvent);
    await act(async () => on.streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS_FAILED", message: "The harness crashed." } } as never));
    await goTo("/chat?session=s_1");
    await settle();
    expect(screen.getByText("The harness crashed.")).toBeTruthy();
    expect(button("Retry")).toBeTruthy();
  });

  it("a refused message is back in the list with the reason", async () => {
    await openPlace(on);
    await write("Go");
    await act(async () => on.streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "BOT_DISABLED", message: "Chief is off." } } as never));
    await wait(HOLD_MS);
    expect(screen.getByText("Chief is off.")).toBeTruthy();
    expect(screen.getByText("Queued follow-ups (1)")).toBeTruthy();
    expect(on.texts()).toEqual(["Go"]);
  });

  it("a message that may not have arrived is sent again only by the person", async () => {
    await openPlace(on);
    await write("Go");
    await act(async () => on.streams.fail(new RemoteError("NETWORK", "Connection lost")));
    await wait(10 * 60_000);
    expect(on.texts()).toEqual(["Go"]);
    expect(screen.getByText("The computer did not confirm this message. It may have arrived.")).toBeTruthy();
    await fireEvent.press(button("Retry"));
    await settle();
    expect(on.texts()).toEqual(["Go", "Go"]);
  });

  it("waits, and says so, while the computer does not answer", async () => {
    await openPlace(on);
    on.pc.answers["chat sessions list"] = failure("SERVER", "locked");
    await write("Go");
    expect(on.texts()).toEqual([]);
    expect(screen.getByText("The computer does not answer. Your message waits here.")).toBeTruthy();
  });
});

describe("the header", () => {
  it("copies the address of the chat, and says so for a moment", async () => {
    await openPlace(on);
    await fireEvent.press(button("Chat actions"));
    await fireEvent.press(screen.getByRole("menuitem", { name: "Copy address" }));
    await settle();
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith("/chat?session=s_1");
    expect(screen.getByText("Copied")).toBeTruthy();
    await wait(4_000);
    expect(screen.queryByText("Copied")).toBeNull();
  });

  it("starts a new chat with the same agent, or without one", async () => {
    await openPlace(on);
    await fireEvent.press(button("New chat"));
    await goTo("/chat?session=s_plain");
    await settle();
    await fireEvent.press(button("New chat"));
    expect(on.gone.filter((address) => !address.includes("session"))).toEqual(["/chat?agent=chief", "/chat?new=1"]);
  });

  it("does not delete a chat whose reply is being written", async () => {
    await openPlace(on);
    await write("Go");
    await on.tell(TURN_START);
    await fireEvent.press(button("Chat actions"));
    await fireEvent.press(screen.getByRole("menuitem", { name: "Delete chat" }));
    expect(screen.queryByText("Delete this chat?")).toBeNull();
  });
});

describe("the box", () => {
  it("names an agent for an @", async () => {
    await openPlace(on);
    await fireEvent.changeText(box(), "Ask @res");
    await fireEvent.press(button("Mention Researcher"));
    expect(box().props.value).toBe("Ask @researcher ");
    // One that is off cannot be asked.
    await fireEvent.changeText(box(), "@risk");
    expect(screen.getByText("No agent matches.")).toBeTruthy();
  });

  it("sends with the model that was picked, and the chat keeps it", async () => {
    await openPlace(on);
    await fireEvent.press(button(/^Sonnet 5\.5/));
    await fireEvent.press(button(/Opus 5\.5/));
    await fireEvent.press(within(screen.getByTestId("bottom-sheet")).getByText("Done"));
    await write("Go");
    expect(on.streams.streamed()[0]).toEqual(["chat", "send", "--ndjson", "--harness", "claude", "--model", "opus", "--", "s_1", "Go"]);
    on.says("s_1", { model: "opus" });
    await on.tell(TURN_START);
    await on.ends("s_1", "Go", "Done.");
    await wait(HOLD_MS);
    await write("Again");
    expect(on.streams.streamed()[1]).toEqual(["chat", "send", "--ndjson", "--", "s_1", "Again"]);
  });
});

describe("a link in a reply", () => {
  const follow = async (address: string) => {
    on.stores("s_1", [messageOf("m_1", "user", "Where?"), messageOf("m_2", "assistant", `Look [there](${address}).`, 9)]);
    await openPlace(on);
    await fireEvent.press(screen.getByRole("link", { name: /there/ }));
    await settle();
  };

  it("opens a page this app has", async () => {
    await follow("/bots/schedules");
    expect(on.gone).toEqual(["/bots/schedules"]);
  });

  it("says that a run opens on the PC", async () => {
    await follow("/runs/r_1");
    expect(on.gone).toEqual([]);
    expect(screen.getByText("Open this on the PC")).toBeTruthy();
  });
});

describe("what is read, and when", () => {
  it("in front only the list, every 15 seconds; in the background nothing", async () => {
    const app = trackAppState(AppState, jest.spyOn);
    await openPlace(on);
    const first = shows();
    const before = lists();
    await wait(60_000);
    expect(lists()).toBe(before + 4);
    expect(shows()).toBe(first);
    await act(async () => app.send("background"));
    const asked = on.pc.sent().length;
    await wait(10 * 60_000);
    expect(on.pc.sent()).toHaveLength(asked);
    expect(on.texts()).toEqual([]);
    await act(async () => app.send("active"));
    await settle();
    expect(shows()).toBe(first + 1);
  });

  it("a chat that did not change is not read again; one that did is", async () => {
    await openPlace(on);
    const first = shows();
    on.says("s_1", { updated_at: NOW.toISOString(), message_count: 4 });
    on.stores("s_1", [...TALK, messageOf("m_3", "user", "From the tablet", 60), messageOf("m_4", "assistant", "Answered there", 70)]);
    await wait(15_000);
    expect(shows()).toBe(first + 1);
    expect(screen.getByText("Answered there")).toBeTruthy();
    await wait(15_000);
    expect(shows()).toBe(first + 1);
  });

  it("keeps the messages when a read fails, says so, and reads again on Try again", async () => {
    await openPlace(on);
    const show = on.pc.answers["chat sessions show"];
    on.pc.answers["chat sessions show"] = failure("SERVER", "The chat store is locked.");
    on.says("s_1", { updated_at: NOW.toISOString() });
    await wait(15_000);
    expect(screen.getByText("The chat could not be refreshed")).toBeTruthy();
    expect(screen.getByLabelText("Messages with Chief")).toBeTruthy();
    on.pc.answers["chat sessions show"] = show;
    await fireEvent.press(button("Try again"));
    await settle();
    expect(screen.queryByText("The chat could not be refreshed")).toBeNull();
  });

  it("beside the list on a tablet the open chat has no way back of its own", async () => {
    setWidth(1194);
    await openPlace(on);
    expect(noButton("Chats")).toBeNull();
    expect(screen.getAllByText(CHAT.title).length).toBeGreaterThan(1);
  });
});

describe("the tablet is turned", () => {
  const turn = async (width: number) => {
    await act(async () => setWidth(width));
    await settle();
  };

  it.each([
    ["on its side", 1_280, 800],
    ["held upright", 800, 1_280],
  ])("the open chat, its box and a reply that is being written stay, %s first", async (_name, from, to) => {
    setWidth(from);
    await openPlace(on);
    await write("And the fees?");
    await on.tell(TURN_START, delta("Three basis points", 2));
    await wait(1_000);
    expect(screen.getByText(/Three basis points/)).toBeTruthy();
    await fireEvent.changeText(box(), "And the slippage?");
    const field = box();
    for (const width of [to, from]) {
      await turn(width);
      // As a truth value: a failure would print the whole element.
      expect(box() === field).toBe(true);
      expect(field.props.value).toBe("And the slippage?");
      expect(screen.getByText(/Three basis points/)).toBeTruthy();
    }
    expect(on.texts()).toEqual(["And the fees?"]);
    expect(on.changes()).toEqual([]);
  });

  it("the filter of the list and the message of a new chat stay", async () => {
    setWidth(1_280);
    await openPlace(on, { new: "1" });
    await fireEvent.changeText(box(), "Hello");
    const field = box();
    await fireEvent.press(button("Filter chats"));
    for (const width of [800, 1_280]) {
      await turn(width);
      expect(screen.getAllByTestId("bottom-sheet", { includeHiddenElements: true })).toHaveLength(1);
      expect(box() === field).toBe(true);
    }
  });
});

describe("a turn of another device", () => {
  it("shows its answer above the text that waited for it, while that text is being answered", async () => {
    on.says("s_1", { work: work("working", "writing") });
    await openPlace(on);
    await write("And the fees?", "Queue");
    await wait(1_000);
    // Between two reads of the row: the runner is the first to learn that the turn is over.
    on.says("s_1", { work: null });
    on.stores("s_1", [...TALK, messageOf("m_3", "user", "Asked on the tablet", 60), messageOf("m_4", "assistant", "Read on the phone", 70)]);
    await wait(2_100);
    expect(on.texts()).toEqual(["And the fees?"]);
    expect(screen.getByText("Read on the phone")).toBeTruthy();
    expect(screen.getAllByText("And the fees?")).toHaveLength(1);
  });
});

describe("Back of an Android phone", () => {
  const back = () => {
    type Listener = Parameters<typeof BackHandler.addEventListener>[1];
    const pressed: Listener[] = [];
    jest.spyOn(BackHandler, "addEventListener").mockImplementation((_event, handler) => {
      pressed.push(handler);
      return { remove: () => void pressed.splice(pressed.indexOf(handler), 1) };
    });
    // The newest listener that says yes takes the press; without one the system does.
    return () => act(async () => [...pressed].reverse().some((handler) => handler({} as Parameters<Listener>[0])));
  };

  it.each([{ session: "s_1" }, { new: "1" }])("leads to the list, as the button in the header does (%p)", async (address) => {
    const press = back();
    await openPlace(on, address);
    await press();
    expect(on.gone).toEqual(["/chat"]);
    // The list is the place itself: there the system decides.
    await press();
    expect(on.gone).toEqual(["/chat"]);
  });

  it("is the system's where the list is beside the chat", async () => {
    setWidth(1_180);
    const press = back();
    await openPlace(on);
    await press();
    expect(on.gone).toEqual([]);
  });
});

import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure } from "../../shared/__tests__/pc";
import { HOME, NOW, TURN_START, button, computer, noButton, openPlace, settle, wait, write, type Computer } from "./place";

// Renew Home, from the menu of the Home chat of an agent (issue 1163): it asks, sends one command, and says what became of it.

let on: Computer;

beforeEach(() => {
  jest.useFakeTimers({ now: NOW });
  on = computer({ "chat sessions renew": { home: { ...HOME, id: "s_home_2", message_count: 0 }, previous: HOME } });
  setWidth(390);
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

const RENEWAL = ["chat", "sessions", "renew", "--bot", "chief", "--if-home", "s_home"];
const ask = async () => {
  await openPlace(on, { session: "s_home" });
  await fireEvent.press(button("Chat actions"));
  await fireEvent.press(screen.getByRole("menuitem", { name: /^Renew Home/ }));
};
/** Every request that names the renewal fails like this. */
const breaks = (kind: ConstructorParameters<typeof RemoteError>[0]) => {
  const answer = on.pc.run.getMockImplementation();
  on.pc.run.mockImplementation(async (argv: string[]) => {
    if (argv[2] === "renew") {
      throw new RemoteError(kind, "No answer", kind === "SERVER" ? 502 : 0);
    }
    return answer?.(argv);
  });
};

it("RENEW-R1 asks first: opening the question and closing it sends nothing", async () => {
  await ask();
  expect(screen.getByText("Renew the Home session of Chief?")).toBeTruthy();
  expect(screen.getByText('The old Home is kept as "Home until …". The new Home is empty, and Chief starts it fresh.')).toBeTruthy();
  await fireEvent.press(button("Cancel"));
  await wait(60_000);
  expect(screen.queryByText("Renew the Home session of Chief?")).toBeNull();
  expect(on.changes()).toEqual([]);
});

it("RENEW-R1 two quick taps renew once, name the Home that is open, and open the new one", async () => {
  await ask();
  const { onClick } = button("Renew Home").props;
  await act(async () => {
    // Both presses are handled before the screen is drawn again.
    onClick?.();
    onClick?.();
  });
  await settle();
  expect(on.changes()).toEqual([RENEWAL]);
  expect(on.gone).toEqual(["/chat?session=s_home_2"]);
  expect(screen.queryByText("Renew the Home session of Chief?")).toBeNull();
});

it("RENEW-R1 a dropped connection sends nothing again until the person does", async () => {
  breaks("NETWORK");
  await ask();
  await fireEvent.press(button("Renew Home"));
  await wait(10 * 60_000);
  expect(on.changes()).toEqual([RENEWAL]);
  await fireEvent.press(button("Try again"));
  await settle();
  // Still for the Home that was open: a renewal that did arrive makes the computer refuse this one.
  expect(on.changes()).toEqual([RENEWAL, RENEWAL]);
});

it.each(["NETWORK", "TIMEOUT", "SERVER", "BAD_RESPONSE"] as const)("RENEW-R2 after %s it is called not confirmed", async (kind) => {
  breaks(kind);
  await ask();
  await fireEvent.press(button("Renew Home"));
  await settle();
  expect(screen.getByText("The computer did not confirm the new Home")).toBeTruthy();
  expect(screen.getByText("It may have started. Look in Chats before you try again.")).toBeTruthy();
  expect(screen.queryByText("Home was not renewed")).toBeNull();
  expect(on.gone).toEqual([]);
});

it("RENEW-R2 a refusal shows the computer's message", async () => {
  on.pc.answers["chat sessions renew"] = failure("BOT_CONFLICT", "Home was renewed already.");
  await ask();
  await fireEvent.press(button("Renew Home"));
  await settle();
  expect(screen.getByText("Home was not renewed")).toBeTruthy();
  expect(screen.getByText("Home was renewed already.")).toBeTruthy();
  expect(on.gone).toEqual([]);
  expect(on.changes()).toHaveLength(1);
});

it("RENEW-R2 a computer that does not let the app do it asks for an update", async () => {
  on.pc.answers["chat sessions renew"] = failure("FORBIDDEN_COMMAND", "remote may not run: chat sessions renew");
  await ask();
  await fireEvent.press(button("Renew Home"));
  await settle();
  expect(screen.getByText("Update vth on the computer to do this from here.")).toBeTruthy();
  expect(screen.queryByText(/remote may not/)).toBeNull();
});

describe("the menu", () => {
  it("has only Renew Home for a Home, which is never renamed or deleted", async () => {
    await openPlace(on, { session: "s_home" });
    await fireEvent.press(button("Chat actions"));
    expect(screen.getAllByRole("menuitem")).toHaveLength(1);
    expect(within(screen.getByRole("menuitem")).getByText("Starts Home again. It is never renamed or deleted.")).toBeTruthy();
  });

  it("has no Renew Home for another chat", async () => {
    await openPlace(on, { session: "s_1" });
    await fireEvent.press(button("Chat actions"));
    expect(screen.getAllByRole("menuitem").map((item) => item.props.accessibilityLabel ?? item.props["aria-label"]).length).toBe(3);
    expect(screen.queryByRole("menuitem", { name: /Renew Home/ })).toBeNull();
  });

  it("does not renew while a reply is being written", async () => {
    await openPlace(on, { session: "s_home" });
    await write("Hello");
    await on.tell(TURN_START);
    await fireEvent.press(button("Chat actions"));
    await fireEvent.press(screen.getByRole("menuitem", { name: /^Renew Home/ }));
    expect(noButton("Cancel")).toBeNull();
    expect(on.changes()).toEqual([]);
  });
});

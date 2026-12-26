import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { Composer } from "../composer";
import { noop, renderIn, wrap } from "./harness";

// Send turns into Stop at the same place, so a quick second tap must not reach Stop.

const composer = (running: boolean, onSend: () => void, onStop: () => void) => (
  <Composer value="Hello" onChange={noop} onSend={onSend} running={running} onStop={onStop} placeholder="Ask" />
);

beforeEach(() => {
  jest.useFakeTimers();
});

afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

const button = () => screen.getByRole("button", { name: /^(Send|Sending|Stop)$/ });

describe("the round button of the composer", () => {
  it.each([0, 50, 300, 700])("SEND-R1 sends one message and stops nothing when it is tapped again after %i ms", async (wait) => {
    const onSend = jest.fn();
    const onStop = jest.fn();
    const view = await renderIn(composer(false, onSend, onStop));

    await fireEvent.press(button());
    await view.rerender(wrap(composer(true, onSend, onStop)));
    await act(async () => jest.advanceTimersByTime(wait));
    await fireEvent.press(button());

    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onStop).not.toHaveBeenCalled();
  });

  it("SEND-R2 is Stop a second after Send, for as long as the reply runs", async () => {
    const onStop = jest.fn();
    const view = await renderIn(composer(false, noop, onStop));
    await fireEvent.press(button());
    await view.rerender(wrap(composer(true, noop, onStop)));

    await act(async () => jest.advanceTimersByTime(1_000));
    await fireEvent.press(screen.getByRole("button", { name: "Stop" }));

    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("SEND-R2 is Stop at once for a reply that was running before", async () => {
    await renderIn(composer(true, noop, noop));

    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
  });
});

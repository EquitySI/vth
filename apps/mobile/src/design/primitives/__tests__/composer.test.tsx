import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { Composer, type ComposerProps } from "../composer";
import { noop, renderIn, wrap } from "./harness";

// Send turns into Stop at the same place, and Queue stands beside it, so a quick second tap must reach neither.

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

/** Both presses are handled before the box is drawn again. */
const twice = (name: string) => {
  const { onClick } = screen.getByRole("button", { name }).props;
  return act(async () => {
    onClick?.();
    onClick?.();
  });
};
const box = (props: Partial<ComposerProps>) => <Composer value="Hello" onChange={noop} onSend={noop} placeholder="Ask" {...props} />;

describe("the round button of the composer", () => {
  it("SEND-R1 takes two presses in one moment for one: Send, Queue and Stop", async () => {
    const onSend = jest.fn();
    const onStop = jest.fn();
    const view = await renderIn(box({ onSend }));
    await twice("Send");
    expect(onSend).toHaveBeenCalledTimes(1);
    await act(async () => jest.advanceTimersByTime(800));
    await view.rerender(wrap(box({ onSend, waits: true })));
    await twice("Queue");
    expect(onSend).toHaveBeenCalledTimes(2);
    await act(async () => jest.advanceTimersByTime(800));
    await view.rerender(wrap(box({ onSend, onStop, running: true })));
    await twice("Queue");
    expect(onSend).toHaveBeenCalledTimes(3);
    await act(async () => jest.advanceTimersByTime(800));
    await twice("Stop");
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledTimes(3);
  });

  it.each([0, 50, 300, 700])("SEND-R1 sends nothing when Stop is tapped again after %i ms and the reply is over", async (wait) => {
    const onSend = jest.fn();
    const onStop = jest.fn();
    const view = await renderIn(box({ onSend, onStop, running: true }));
    await fireEvent.press(button());
    // What was typed for later is still in the box, and Send stands where Stop was.
    await view.rerender(wrap(box({ onSend, onStop })));
    await act(async () => jest.advanceTimersByTime(wait));
    await fireEvent.press(button());
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(onSend).not.toHaveBeenCalled();
  });

  it.each([0, 300, 700])("SEND-R1 stops nothing when Queue is tapped and then its neighbour after %i ms", async (wait) => {
    const onSend = jest.fn();
    const onStop = jest.fn();
    await renderIn(box({ onSend, onStop, running: true }));
    await fireEvent.press(screen.getByRole("button", { name: "Queue" }));
    await act(async () => jest.advanceTimersByTime(wait));
    await fireEvent.press(button());
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onStop).not.toHaveBeenCalled();
  });

  it("offers Queue beside Stop only when something is typed", async () => {
    const view = await renderIn(box({ value: " ", onStop: noop, running: true }));
    expect(screen.queryByRole("button", { name: "Queue" })).toBeNull();
    await view.rerender(wrap(box({ onStop: noop, running: true })));
    expect(screen.getByRole("button", { name: "Queue" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
  });

  it("cannot be pressed with nothing typed, or a text that is too long", async () => {
    const view = await renderIn(box({ value: "  \n" }));
    expect(button()).toBeDisabled();
    await view.rerender(wrap(box({ sendDisabled: true })));
    expect(button()).toBeDisabled();
  });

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

describe("the agents that fit an @", () => {
  it("are listed above the box, and a press names one", async () => {
    const onMention = jest.fn();
    const view = await renderIn(box({ mentions: [{ id: "scout", name: "Scout", lead: null }], onMention }));
    await fireEvent.press(screen.getByRole("button", { name: "Mention Scout" }));
    expect(onMention).toHaveBeenCalledWith("scout");
    await view.rerender(wrap(box({ mentions: [], onMention })));
    expect(screen.getByText("No agent matches.")).toBeTruthy();
    await view.rerender(wrap(box({ mentions: undefined, onMention })));
    expect(screen.queryByText("No agent matches.")).toBeNull();
  });
});

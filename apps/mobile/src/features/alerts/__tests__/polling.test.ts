import { createPollChain } from "../polling";

describe("createPollChain (Spec 30 Section 6.8 & 6.10.8)", () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("polls immediately on start and then every intervalMs", async () => {
    const action = jest.fn().mockResolvedValue(undefined);
    const controller = createPollChain(action, 3000);

    controller.start();
    expect(action).toHaveBeenCalledTimes(1);

    // Fast-forward 3000 ms
    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(2);

    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(3);

    controller.stop();
    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(3); // Stopped
  });

  it("does not overlap requests when action is slow", async () => {
    let resolveAction!: () => void;
    const action = jest.fn().mockImplementation(() => {
      return new Promise<void>((resolve) => {
        resolveAction = resolve;
      });
    });

    const controller = createPollChain(action, 3000);
    controller.start();
    expect(action).toHaveBeenCalledTimes(1);

    // 2000 ms pass while request is still in-flight
    await jest.advanceTimersByTimeAsync(2000);
    expect(action).toHaveBeenCalledTimes(1);

    // Resolve the first action at t=2000
    resolveAction();
    await Promise.resolve();

    // Next request should only be scheduled 3000 ms AFTER resolution (t=5000)
    await jest.advanceTimersByTimeAsync(2999);
    expect(action).toHaveBeenCalledTimes(1);

    await jest.advanceTimersByTimeAsync(2);
    expect(action).toHaveBeenCalledTimes(2);

    controller.stop();
  });

  it("stops polling when blurred and resumes immediately on focus", async () => {
    const action = jest.fn().mockResolvedValue(undefined);
    const controller = createPollChain(action, 3000);

    controller.start();
    expect(action).toHaveBeenCalledTimes(1);

    // Screen blurs
    controller.onBlur();

    await jest.advanceTimersByTimeAsync(6000);
    expect(action).toHaveBeenCalledTimes(1); // Nothing sent while blurred

    // Screen regains focus
    controller.onFocus();
    expect(action).toHaveBeenCalledTimes(2); // Fires immediately on focus

    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(3);

    controller.stop();
  });

  it("stops polling when app is backgrounded and resumes on active", async () => {
    const action = jest.fn().mockResolvedValue(undefined);
    const controller = createPollChain(action, 3000);

    controller.start();
    expect(action).toHaveBeenCalledTimes(1);

    // App goes to background
    controller.onAppStateChange("background");

    await jest.advanceTimersByTimeAsync(6000);
    expect(action).toHaveBeenCalledTimes(1); // Nothing sent while in background

    // App returns to active
    controller.onAppStateChange("active");
    expect(action).toHaveBeenCalledTimes(2); // Fires immediately on active

    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(3);

    controller.stop();
  });

  it("continues polling even if action rejects with an error", async () => {
    const action = jest
      .fn()
      .mockRejectedValueOnce(new Error("Network failed"))
      .mockResolvedValue(undefined);

    const controller = createPollChain(action, 3000);
    controller.start();
    expect(action).toHaveBeenCalledTimes(1);

    await Promise.resolve();
    await jest.advanceTimersByTimeAsync(3000);
    expect(action).toHaveBeenCalledTimes(2);

    controller.stop();
  });
});

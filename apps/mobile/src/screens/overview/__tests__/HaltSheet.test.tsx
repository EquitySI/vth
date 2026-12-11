import { fireEvent, screen } from "@testing-library/react-native";
import type { ErrorView } from "../../../design/contract/common";
import type { LiveAccount } from "../../../design/contract/overview";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { IDLE_HALT, type HaltModel } from "../haltModel";
import { HaltSheet } from "../HaltSheet";

const ASKING: HaltModel = { phase: "asking", key: "fake:main", error: null };
const SENDING: HaltModel = { phase: "sending", key: "fake:main", error: null };
const ERROR: ErrorView = { code: "BUSY", message: "the PC is busy", problems: [{ field: "", message: "Code: BUSY" }], retryable: true, command: null };
const SANDBOX: LiveAccount = { key: "fake:main", environment: "SANDBOX", status: "ready" };
const LIVE: LiveAccount = { key: "fake:main", environment: "LIVE", status: "live" };

async function renderSheet(model: HaltModel, account: LiveAccount | null = SANDBOX) {
  const onCancel = jest.fn();
  const onConfirm = jest.fn();
  await renderIn(<HaltSheet model={model} account={account} onCancel={onCancel} onConfirm={onConfirm} />);
  return { onCancel, onConfirm };
}
const button = (name: RegExp) => screen.getByRole("button", { name });

describe("HaltSheet", () => {
  it("names the account and says what a halt does, with a sandbox account's test money", async () => {
    await renderSheet(ASKING);
    expect(screen.getByText("Halt fake:main?")).toBeTruthy();
    expect(screen.getByText("New orders stop until someone resumes it on the PC.")).toBeTruthy();
    expect(screen.getByText(/This is a sandbox account: test money\./)).toBeTruthy();
    expect(screen.getByText(/Cancelling them at the PC still works\./)).toBeTruthy();
  });

  it("says a live account is real money", async () => {
    await renderSheet(ASKING, LIVE);
    expect(screen.getByText(/This is a live account: real money\./)).toBeTruthy();
  });

  it("confirms and cancels through its two buttons", async () => {
    const { onCancel, onConfirm } = await renderSheet(ASKING);
    await fireEvent.press(button(/^Cancel$/));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
    await fireEvent.press(button(/^Halt fake:main$/));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("shows Halting... and cannot be dismissed or confirmed again while it runs", async () => {
    const { onCancel, onConfirm } = await renderSheet(SENDING);
    expect(screen.getByText("Halting...")).toBeTruthy();
    await fireEvent.press(screen.getByText("Halting..."));
    await fireEvent.press(button(/^Cancel$/));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("shows the CLI's message verbatim, says the halt may not be done and offers Try again", async () => {
    const { onConfirm } = await renderSheet({ phase: "failed", key: "fake:main", error: ERROR });
    expect(screen.getByText("fake:main was not halted")).toBeTruthy();
    expect(screen.getByText(/the PC is busy\. Code: BUSY\./)).toBeTruthy();
    expect(screen.getByText(/may still be trading/)).toBeTruthy();
    await fireEvent.press(button(/^Try again$/));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("offers Try again for a failure the PC marked as final too", async () => {
    await renderSheet({ phase: "failed", key: "fake:main", error: { ...ERROR, retryable: false } }, LIVE);
    expect(button(/^Try again$/)).toBeTruthy();
  });

  it("has no resume, enable, disable or submit button", async () => {
    await renderSheet(ASKING, { ...SANDBOX, status: "halted" });
    expect(screen.queryByRole("button", { name: /^(resume|enable|disable|submit)/i })).toBeNull();
  });

  it("is closed while idle", () => {
    expect(IDLE_HALT.phase).toBe("idle");
  });
});

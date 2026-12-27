import { fireEvent, screen } from "@testing-library/react-native";
import type { ErrorView } from "../../../design/contract/common";
import type { LiveAccount } from "../../../design/contract/overview";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { IDLE_HALT, type HaltModel } from "../haltModel";
import { HaltSheet } from "../HaltSheet";
import { TIMEOUT_MESSAGE, type RemoteErrorKind } from "../../../api/errors";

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

  it.each([
    ["en", "The halt of fake:main is not confirmed", "The PC did not answer in time. The PC did not confirm the halt, so it may still be trading. If it keeps failing, halt it at the PC."],
    ["vi", "Chưa xác nhận được Halt của fake:main", "PC không trả lời kịp. PC chưa xác nhận Halt nên tài khoản có thể vẫn đang giao dịch. Nếu vẫn không được, hãy Halt tại PC."],
  ] as const)("says in words that the PC took too long, and that the halt is not confirmed (%s)", async (locale, title, text) => {
    const error: ErrorView = { code: "TIMEOUT", message: TIMEOUT_MESSAGE, problems: [], retryable: true, command: null };
    await renderIn(<HaltSheet model={{ phase: "failed", key: "fake:main", error }} account={SANDBOX} onCancel={jest.fn()} onConfirm={jest.fn()} />, "light", locale);
    expect(screen.getByText(title)).toBeTruthy();
    expect(screen.getByText(text)).toBeTruthy();
  });

  // Every way a request can fail, and what the sheet may claim about the halt.
  const CLAIMS: Record<RemoteErrorKind | "HALT_NOT_CONFIRMED" | "NOT_PAIRED" | "CONNECTOR_UNREACHABLE", "open" | "no"> = {
    NETWORK: "open",
    TIMEOUT: "open",
    ABORTED: "open",
    SERVER: "open",
    BAD_RESPONSE: "open",
    HALT_NOT_CONFIRMED: "open",
    UNAUTHORIZED: "no",
    FORBIDDEN_COMMAND: "no",
    PAIR_CODE_INVALID: "no",
    PAIR_RATE_LIMITED: "no",
    TOO_MANY_CALLS: "no",
    NOT_FOUND: "no",
    CALL_NOT_FOUND: "no",
    INVALID_REQUEST: "no",
    CERTIFICATE: "no",
    NOT_PAIRED: "no",
    CONNECTOR_UNREACHABLE: "no",
  };

  it.each(Object.entries(CLAIMS))("HALT-R2 after %s says what is known, and offers the button again", async (code, claim) => {
    const { onConfirm } = await renderSheet({ phase: "failed", key: "fake:main", error: { ...ERROR, code } });

    expect(screen.getByText(claim === "open" ? "The halt of fake:main is not confirmed" : "fake:main was not halted")).toBeTruthy();
    expect(screen.queryByText(claim === "open" ? "fake:main was not halted" : "The halt of fake:main is not confirmed")).toBeNull();
    expect(button(/^Try again$/)).toBeTruthy();
    expect(button(/^Halt fake:main$/)).toBeTruthy();
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("HALT-R2 says so in Vietnamese", async () => {
    await renderIn(<HaltSheet model={{ phase: "failed", key: "fake:main", error: { ...ERROR, code: "NETWORK" } }} account={SANDBOX} onCancel={jest.fn()} onConfirm={jest.fn()} />, "light", "vi");

    expect(screen.getByText("Chưa xác nhận được Halt của fake:main")).toBeTruthy();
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

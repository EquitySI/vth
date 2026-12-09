import React from "react";
import { fireEvent, render } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { HaltSheet, IDLE_HALT, haltReducer, type HaltModel } from "../HaltSheet";
import { ACCOUNT, ACCOUNT_HALTED } from "./fixtures";

const ASKING: HaltModel = { phase: "asking", key: "fake:main", error: null };
const SENDING: HaltModel = { phase: "sending", key: "fake:main", error: null };
const ERROR = { message: "the PC is busy", problems: ["Code: BUSY"] };

describe("haltReducer: ask, send, fail, done", () => {
  it("asks first and sends only from the question", () => {
    expect(haltReducer(IDLE_HALT, { type: "send" })).toBe(IDLE_HALT);
    expect(haltReducer(IDLE_HALT, { type: "ask", key: "fake:main" })).toEqual(ASKING);
    expect(haltReducer(ASKING, { type: "send" })).toEqual(SENDING);
  });

  it("sends nothing a second time while a halt is on its way", () => {
    expect(haltReducer(SENDING, { type: "send" })).toBe(SENDING);
    expect(haltReducer(SENDING, { type: "ask", key: "fake:other" })).toBe(SENDING);
    expect(haltReducer(SENDING, { type: "cancel" })).toBe(SENDING);
  });

  it("cancels a question and an error, and keeps the error until the next ask", () => {
    expect(haltReducer(ASKING, { type: "cancel" })).toBe(IDLE_HALT);
    const failed = haltReducer(SENDING, { type: "failed", error: ERROR });
    expect(failed).toEqual({ phase: "failed", key: "fake:main", error: ERROR });
    expect(haltReducer(failed, { type: "cancel" })).toBe(IDLE_HALT);
    // Try again is one more confirmation: one more send.
    expect(haltReducer(failed, { type: "send" })).toEqual(SENDING);
  });

  it("ignores a failure or a result nobody is waiting for", () => {
    expect(haltReducer(ASKING, { type: "failed", error: ERROR })).toBe(ASKING);
    expect(haltReducer(IDLE_HALT, { type: "done" })).toBe(IDLE_HALT);
    expect(haltReducer(ASKING, { type: "done" })).toBe(ASKING);
    expect(haltReducer(SENDING, { type: "done" })).toBe(IDLE_HALT);
  });

  it("closes a question for an account that another device halted", () => {
    expect(haltReducer(ASKING, { type: "done", key: "fake:main" })).toBe(IDLE_HALT);
    expect(haltReducer(ASKING, { type: "done", key: "fake:other" })).toBe(ASKING);
    expect(haltReducer(SENDING, { type: "done", key: "fake:main" })).toBe(SENDING);
  });
});

async function renderSheet(model: HaltModel, account = ACCOUNT) {
  const onCancel = jest.fn();
  const onConfirm = jest.fn();
  const view = await render(
    <ThemeProvider>
      <HaltSheet model={model} account={account} onCancel={onCancel} onConfirm={onConfirm} />
    </ThemeProvider>
  );
  return { ...view, onCancel, onConfirm };
}

describe("HaltSheet", () => {
  it("renders nothing while idle", async () => {
    const { queryByTestId } = await renderSheet(IDLE_HALT);
    expect(queryByTestId("halt-sheet")).toBeNull();
  });

  it("names the account and says what a halt does, with a sandbox account's test money", async () => {
    const { getByText } = await renderSheet(ASKING);
    expect(getByText("Halt fake:main?")).toBeTruthy();
    expect(getByText("New orders stop until someone resumes it on the PC.")).toBeTruthy();
    expect(getByText(/This is a sandbox account: test money\./)).toBeTruthy();
    expect(getByText(/Cancelling them at the PC still works\./)).toBeTruthy();
  });

  it("says a live account is real money", async () => {
    const { getByText } = await renderSheet(ASKING, { ...ACCOUNT, environment: "LIVE" });
    expect(getByText(/This is a live account: real money\./)).toBeTruthy();
  });

  it("confirms and cancels through its two buttons", async () => {
    const { getByTestId, onCancel, onConfirm } = await renderSheet(ASKING);

    await fireEvent.press(getByTestId("halt-sheet-cancel"));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("shows Halting... and cannot be dismissed or confirmed again while it runs", async () => {
    const { getByTestId, getByText, onCancel, onConfirm } = await renderSheet(SENDING);

    expect(getByText("Halting...")).toBeTruthy();
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await fireEvent.press(getByTestId("halt-sheet-cancel"));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("shows the CLI's message verbatim, says the halt may not be done and offers Try again", async () => {
    const failed: HaltModel = { phase: "failed", key: "fake:main", error: ERROR };
    const { getByTestId, getByText, onConfirm } = await renderSheet(failed);

    expect(getByText("fake:main was not halted")).toBeTruthy();
    expect(getByText("the PC is busy")).toBeTruthy();
    expect(getByText("Code: BUSY")).toBeTruthy();
    expect(getByText(/It may still be trading\./)).toBeTruthy();
    expect(getByText("Try again")).toBeTruthy();

    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("has no resume, enable, disable or submit button", async () => {
    const { queryByText } = await renderSheet(ASKING, ACCOUNT_HALTED);
    expect(queryByText(/^(resume|enable|disable|submit)/i)).toBeNull();
  });
});
